import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { DatePipe } from '@angular/common';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { MAX_PUNTOS, hasLetter, noBlank } from '../../core/validators';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged, finalize, forkJoin, interval, of, switchMap } from 'rxjs';
import { HelpTipComponent } from '../../core/help-tip.component';
import { apiErrorMessage } from '../../core/api-error';
import { ActividadService } from '../../core/actividad.service';
import { AuthService } from '../../core/auth.service';
import { Activity, MyThanks, Progress } from '../../core/models/activity.model';
import { Project, ProjectMember } from '../../core/models/project.model';
import { InviteCandidate, ProyectoService } from '../../core/proyecto.service';
import { ContributionPanelComponent } from './contribution-panel.component';

type ProjectView = 'resumen' | 'actividades' | 'integrantes' | 'contribuciones';

interface AttentionItem {
  key: string;
  icon: string;
  text: string;
}

@Component({
  selector: 'app-project-detail',
  standalone: true,
  imports: [DatePipe, ReactiveFormsModule, RouterLink, ContributionPanelComponent, HelpTipComponent],
  templateUrl: './project-detail.component.html',
  styleUrl: './project-detail.component.css',
})
export class ProjectDetailComponent implements OnInit {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);
  private syncing = false;
  private readonly fb = inject(FormBuilder);
  private readonly projects = inject(ProyectoService);
  readonly auth = inject(AuthService);
  readonly activityService = inject(ActividadService);
  readonly project = signal<Project | null>(null);
  readonly members = signal<ProjectMember[]>([]);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly inviteMessage = signal('');
  readonly inviting = signal(false);
  readonly showActivityForm = signal(false);
  readonly creatingActivity = signal(false);
  readonly activityError = signal('');
  readonly candidates = signal<InviteCandidate[]>([]);
  readonly candidateQuery = signal('');
  private readonly candidateSearch = new Subject<string>();
  /** Fecha de hoy (AAAA-MM-DD, hora local) para no permitir fechas límite pasadas. */
  readonly today = localDate(new Date());
  readonly activeAdvanceActivity = signal<number | null>(null);
  readonly sendingAdvance = signal(false);
  readonly reviewingAdvance = signal<number | null>(null);
  readonly rejectingAdvance = signal<number | null>(null);
  readonly rejectComment = signal('');
  readonly rejectError = signal('');
  readonly thankingAdvance = signal<number | null>(null);
  readonly thankMessage = signal('');
  readonly thankError = signal('');
  readonly sendingThanks = signal(false);
  readonly myThanks = signal<MyThanks | null>(null);
  readonly voteDrafts = signal<Record<number, number>>({});
  readonly voting = signal<number | null>(null);
  readonly refreshContribution = signal(0);
  readonly showInvite = signal(false);
  readonly view = signal<ProjectView>('resumen');
  readonly views: { id: ProjectView; label: string; icon: string }[] = [
    { id: 'resumen', label: 'Resumen', icon: '⌂' },
    { id: 'actividades', label: 'Actividades', icon: '☷' },
    { id: 'integrantes', label: 'Integrantes', icon: '♧' },
    { id: 'contribuciones', label: 'Contribuciones / Cierre de fase', icon: '▥' },
  ];
  /** Pendientes de la persona: votos, revisiones y avances por registrar. */
  readonly attention = computed<AttentionItem[]>(() => {
    const me = this.auth.user()?.id;
    const items: AttentionItem[] = [];
    if (this.concluded()) {
      return items;
    }
    for (const activity of this.activityService.activities()) {
      const advances = this.activityService.advances()[activity.id] ?? [];
      if (activity.estado === 'votacion' && activity.mi_voto === null) {
        items.push({ key: `v${activity.id}`, icon: '✦', text: `Vota los puntos de «${activity.nombre}»` });
      }
      for (const progress of advances) {
        if (this.canReview(progress)) {
          items.push({
            key: `r${progress.id}`,
            icon: '✓',
            text: `Revisa el avance de ${this.memberName(progress.usuario_id)} en «${activity.nombre}»`,
          });
        }
      }
      if (this.canSubmitAdvance(activity) && activity.responsable_id === me) {
        const dl = this.deadlineState(activity);
        const when = dl === 'late' ? ' (fecha límite vencida)' : dl === 'soon' ? ` (entrega el ${activity.fecha_limite})` : '';
        items.push({ key: `a${activity.id}`, icon: dl === 'late' ? '⚠' : '↗', text: `Registra tu avance en «${activity.nombre}»${when}` });
      }
    }
    return items;
  });
  readonly isLeader = computed(
    () => this.project()?.creado_por_id === this.auth.user()?.id,
  );
  readonly leaderId = computed(
    () => this.members().find((member) => member.rol === 'lider')?.id ?? this.project()?.creado_por_id,
  );
  readonly concluded = computed(() => this.project()?.estado === 'concluido');
  readonly totalPoints = computed(() =>
    this.activityService
      .activities()
      .filter((activity) => activity.estado !== 'votacion')
      .reduce(
      (total, activity) => total + (activity.puntos_acordados ?? 0),
      0,
    ),
  );
  readonly approvedPoints = computed(() =>
    this.activityService
      .activities()
      .filter((activity) => activity.estado === 'completada')
      .reduce((total, activity) => total + (activity.puntos_acordados ?? 0), 0),
  );
  readonly overallProgress = computed(() =>
    this.totalPoints() > 0
      ? Math.round((this.approvedPoints() / this.totalPoints()) * 100)
      : 0,
  );
  private projectId = 0;

  readonly inviteForm = this.fb.nonNullable.group({
    correo: ['', [Validators.required, Validators.email, Validators.maxLength(254)]],
  });
  readonly activityForm = this.fb.nonNullable.group({
    nombre: ['', [Validators.required, Validators.maxLength(160), noBlank, hasLetter]],
    descripcion: ['', Validators.maxLength(1000)],
    puntos_acordados: [1, [Validators.required, Validators.min(0.5), Validators.max(MAX_PUNTOS)]],
    responsable_id: ['', Validators.required],
    fecha_limite: [''],
    propuesta_visible: [true],
  });
  readonly advanceForm = this.fb.nonNullable.group({
    descripcion: ['', [Validators.required, Validators.maxLength(4000), noBlank]],
    url_evidencia: ['', [Validators.maxLength(500), Validators.pattern(/^\s*$|^\s*https?:\/\/[^\s/]+\S*\s*$/i)]],
  });

  ngOnInit(): void {
    this.route.queryParamMap.subscribe((query) => {
      const requested = query.get('vista') as ProjectView | null;
      this.view.set(this.views.some((v) => v.id === requested) ? requested! : 'resumen');
    });
    this.route.paramMap.subscribe((params) => {
      const id = Number(params.get('id'));
      if (Number.isInteger(id) && id > 0) {
        this.loadProject(id);
      }
    });
    // Sugerencias de correo mientras el líder escribe (espera a que deje de teclear).
    this.candidateSearch
      .pipe(
        debounceTime(250),
        distinctUntilChanged(),
        switchMap((q) => (q.length >= 3 && this.projectId ? this.projects.searchCandidates(this.projectId, q) : of([]))),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({ next: (list) => this.candidates.set(list), error: () => this.candidates.set([]) });
    // Sincronización automática: lo que hacen los demás integrantes aparece solo.
    interval(5000)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(() => this.syncInBackground());
  }

  /** Refresca en segundo plano sin mostrar "cargando" ni perder lo que estás escribiendo. */
  syncInBackground(): void {
    if (!this.projectId || this.syncing || this.loading() || document.hidden) {
      return;
    }
    this.syncing = true;
    forkJoin({
      project: this.projects.getById(this.projectId),
      members: this.projects.getMembers(this.projectId),
      activities: this.activityService.sync(this.projectId),
      thanks: this.activityService.myThanks(this.projectId),
    })
      .pipe(finalize(() => (this.syncing = false)))
      .subscribe({
        next: ({ project, members, thanks }) => {
          if (JSON.stringify(thanks) !== JSON.stringify(this.myThanks())) {
            this.myThanks.set(thanks);
          }
          if (JSON.stringify(project) !== JSON.stringify(this.project())) {
            this.project.set(project);
          }
          if (JSON.stringify(members) !== JSON.stringify(this.members())) {
            this.members.set(members);
          }
          this.refreshContribution.update((n) => n + 1);
        },
        // Un fallo momentáneo de red no debe interrumpir a la persona; se reintenta en 5 s.
        error: () => undefined,
      });
  }

  loadProject(id: number): void {
    this.projectId = id;
    this.loading.set(true);
    this.error.set('');
    forkJoin({
      project: this.projects.getById(id),
      members: this.projects.getMembers(id),
      activities: this.activityService.sync(id),
      thanks: this.activityService.myThanks(id),
    })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe({
        next: ({ project, members, thanks }) => {
          this.myThanks.set(thanks);
          this.project.set(project);
          this.members.set(members);
        },
        error: (error: unknown) =>
          this.error.set(apiErrorMessage(error, 'No se pudo cargar el proyecto.')),
      });
  }

  go(view: ProjectView): void {
    this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { vista: view === 'resumen' ? null : view },
      replaceUrl: true,
    });
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  countByState(estado: Activity['estado']): number {
    return this.activityService.activities().filter((activity) => activity.estado === estado).length;
  }

  memberStats(memberId: number): { total: number; done: number; points: number } {
    const mine = this.activityService.activities().filter((a) => a.responsable_id === memberId);
    const done = mine.filter((a) => a.estado === 'completada');
    return {
      total: mine.length,
      done: done.length,
      points: done.reduce((total, a) => total + (a.puntos_acordados ?? 0), 0),
    };
  }

  memberName(id: number): string {
    return this.members().find((member) => member.id === id)?.nombre ?? 'Integrante';
  }

  status(activity: Activity): string {
    return this.activityService.activityStatus(activity);
  }

  toggleActivityForm(): void {
    this.showActivityForm.update((value) => !value);
  }

  statusClass(activity: Activity): string {
    const status = this.status(activity);
    return status === 'aprobada'
      ? 'status-approved'
      : status === 'en_revision' || status === 'en votación'
        ? 'status-progress'
        : 'status-pending';
  }

  canSubmitAdvance(activity: Activity): boolean {
    return (
      activity.responsable_id === this.auth.user()?.id &&
      !this.concluded() &&
      activity.estado === 'pendiente' &&
      activity.fase === this.project()?.fase_actual &&
      !(this.activityService.advances()[activity.id] ?? []).some(
        (advance) => advance.estado === 'pendiente',
      )
    );
  }

  statusLabel(activity: Activity): string {
    const labels: Record<string, string> = {
      'en votación': 'En votación',
      pendiente: 'Pendiente',
      en_revision: 'En revisión',
      aprobada: 'Aprobada',
    };
    return labels[this.status(activity)] ?? this.status(activity);
  }

  /** El líder revisa al equipo; los avances del líder los revisa otro integrante. */
  canReview(progress: Progress): boolean {
    const me = this.auth.user()?.id;
    if (progress.estado !== 'pendiente' || progress.usuario_id === me) {
      return false;
    }
    return this.isLeader() || progress.usuario_id === this.leaderId();
  }

  voteValue(activity: Activity): number {
    return this.voteDrafts()[activity.id] ?? activity.mi_voto ?? activity.puntos_acordados ?? 1;
  }

  setVote(activity: Activity, value: string): void {
    this.voteDrafts.update((drafts) => ({ ...drafts, [activity.id]: Number(value) }));
  }

  vote(activity: Activity): void {
    const puntos = this.voteValue(activity);
    if (!(puntos > 0 && puntos <= MAX_PUNTOS) || this.voting()) {
      if (!this.voting()) {
        this.error.set(`Vota con un número mayor que 0 y hasta ${MAX_PUNTOS} puntos.`);
      }
      return;
    }
    this.voting.set(activity.id);
    this.activityService
      .vote(activity.id, puntos)
      .pipe(finalize(() => this.voting.set(null)))
      .subscribe({
        next: () => this.refreshContribution.update((n) => n + 1),
        error: (error: unknown) => this.error.set(apiErrorMessage(error, 'No se pudo registrar tu voto.')),
      });
  }

  closeVote(activity: Activity): void {
    this.voting.set(activity.id);
    this.activityService
      .closeVote(activity.id)
      .pipe(finalize(() => this.voting.set(null)))
      .subscribe({
        next: () => this.refreshContribution.update((n) => n + 1),
        error: (error: unknown) => this.error.set(apiErrorMessage(error, 'No se pudo cerrar la votación.')),
      });
  }

  onProjectChanged(project: Project): void {
    this.loadProject(project.id);
  }

  pendingAdvances(activity: Activity): Progress[] {
    return (this.activityService.advances()[activity.id] ?? []).filter(
      (advance) => advance.estado === 'pendiente',
    );
  }

  onInviteInput(value: string): void {
    const q = value.trim().toLowerCase();
    this.candidateQuery.set(q);
    if (q.length < 3) {
      this.candidates.set([]);
    }
    this.candidateSearch.next(q);
  }

  pickCandidate(candidate: InviteCandidate): void {
    this.inviteForm.controls.correo.setValue(candidate.correo);
    this.candidates.set([]);
    this.candidateQuery.set('');
  }

  /** El correo escrito completo no corresponde a ninguna cuenta disponible. */
  noAccountFound(): boolean {
    const q = this.candidateQuery();
    return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(q) && !this.candidates().some((c) => c.correo === q);
  }

  /** Estado de la fecha límite de una actividad todavía sin aprobar. */
  deadlineState(activity: Activity): 'late' | 'soon' | 'ok' | null {
    if (!activity.fecha_limite || activity.estado === 'completada') {
      return null;
    }
    const days = Math.round(
      (new Date(activity.fecha_limite + 'T00:00:00').getTime() - new Date(this.today + 'T00:00:00').getTime()) / 86400000,
    );
    if (this.pendingAdvances(activity).length) {
      return 'ok';
    }
    return days < 0 ? 'late' : days <= 2 ? 'soon' : 'ok';
  }

  invite(): void {
    if (this.inviteForm.invalid || this.inviting()) {
      this.inviteForm.markAllAsTouched();
      return;
    }
    this.inviteMessage.set('');
    this.inviting.set(true);
    this.projects
      .invite(this.projectId, this.inviteForm.controls.correo.value.trim())
      .pipe(finalize(() => this.inviting.set(false)))
      .subscribe({
        next: () => {
          this.inviteForm.reset();
          this.candidates.set([]);
          this.candidateQuery.set('');
          this.inviteMessage.set('Invitación enviada. Tu compañero la verá en su panel.');
        },
        error: (error: unknown) =>
          this.inviteMessage.set(apiErrorMessage(error, 'No se pudo enviar la invitación.')),
      });
  }

  createActivity(): void {
    if (this.activityForm.invalid || this.creatingActivity()) {
      this.activityForm.markAllAsTouched();
      return;
    }
    const form = this.activityForm.getRawValue();
    this.activityError.set('');
    const key = (name: string) => name.trim().replace(/\s+/g, ' ').toLocaleLowerCase('es');
    const fase = this.project()?.fase_actual;
    if (this.activityService.activities().some((a) => a.fase === fase && key(a.nombre) === key(form.nombre))) {
      this.activityError.set(`Ya existe una actividad llamada «${form.nombre.trim()}» en esta fase.`);
      return;
    }
    if (form.fecha_limite && form.fecha_limite < this.today) {
      this.activityError.set('La fecha límite no puede ser una fecha pasada.');
      return;
    }
    this.creatingActivity.set(true);
    this.activityService
      .create(this.projectId, {
        nombre: form.nombre.trim(),
        descripcion: form.descripcion.trim() || null,
        puntos_acordados: Number(form.puntos_acordados),
        responsable_id: Number(form.responsable_id),
        fecha_limite: form.fecha_limite || null,
        propuesta_visible: form.propuesta_visible,
      })
      .pipe(finalize(() => this.creatingActivity.set(false)))
      .subscribe({
        next: (activity) => {
          this.activityService.loadAdvances(activity.id).subscribe({
            error: (error: unknown) =>
              this.error.set(apiErrorMessage(error, 'No se pudieron cargar los avances.')),
          });
          this.activityForm.reset({
            nombre: '',
            descripcion: '',
            puntos_acordados: 1,
            responsable_id: '',
            fecha_limite: '',
            propuesta_visible: true,
          });
          this.showActivityForm.set(false);
        },
        error: (error: unknown) =>
          this.activityError.set(apiErrorMessage(error, 'No se pudo crear la actividad.')),
      });
  }

  toggleAdvance(activityId: number): void {
    this.activeAdvanceActivity.set(
      this.activeAdvanceActivity() === activityId ? null : activityId,
    );
    this.advanceForm.reset();
  }

  submitAdvance(activityId: number): void {
    if (this.advanceForm.invalid || this.sendingAdvance()) {
      this.advanceForm.markAllAsTouched();
      return;
    }
    const form = this.advanceForm.getRawValue();
    this.sendingAdvance.set(true);
    this.activityService
      .submitAdvance(activityId, {
        descripcion: form.descripcion.trim(),
        url_evidencia: form.url_evidencia.trim() || null,
      })
      .pipe(finalize(() => this.sendingAdvance.set(false)))
      .subscribe({
        next: () => {
          this.error.set('');
          this.activeAdvanceActivity.set(null);
          this.advanceForm.reset();
        },
        error: (error: unknown) =>
          this.error.set(apiErrorMessage(error, 'No se pudo registrar el avance.')),
      });
  }

  review(
    progress: Progress,
    activityId: number,
    estado: 'aprobado' | 'rechazado',
    comentario: string | null = null,
  ): void {
    this.reviewingAdvance.set(progress.id);
    this.activityService
      .reviewAdvance(progress.id, activityId, estado, comentario)
      .pipe(finalize(() => this.reviewingAdvance.set(null)))
      .subscribe({
        next: () => {
          this.cancelReject();
          this.refreshContribution.update((n) => n + 1);
        },
        error: (error: unknown) =>
          this.error.set(apiErrorMessage(error, 'No se pudo revisar el avance.')),
      });
  }

  startReject(progress: Progress): void {
    this.rejectingAdvance.set(progress.id);
    this.rejectComment.set('');
    this.rejectError.set('');
  }

  cancelReject(): void {
    this.rejectingAdvance.set(null);
    this.rejectComment.set('');
    this.rejectError.set('');
  }

  /** Se agradece un avance aprobado de otra persona, una vez. */
  canThank(progress: Progress): boolean {
    const me = this.auth.user()?.id;
    return (
      progress.estado === 'aprobado' &&
      progress.usuario_id !== me &&
      !progress.agradecimientos.some((g) => g.de_usuario_id === me)
    );
  }

  startThank(progress: Progress): void {
    this.thankingAdvance.set(progress.id);
    this.thankMessage.set('');
    this.thankError.set('');
  }

  cancelThank(): void {
    this.thankingAdvance.set(null);
    this.thankError.set('');
  }

  sendThanks(progress: Progress, activityId: number): void {
    const mensaje = this.thankMessage().trim();
    if (mensaje.length < 15) {
      this.thankError.set('Cuéntale qué hizo y cómo te ayudó (al menos 15 caracteres).');
      return;
    }
    this.sendingThanks.set(true);
    this.activityService
      .thank(progress.id, activityId, mensaje)
      .pipe(finalize(() => this.sendingThanks.set(false)))
      .subscribe({
        next: () => this.cancelThank(),
        error: (error: unknown) =>
          this.thankError.set(apiErrorMessage(error, 'No se pudo enviar el agradecimiento.')),
      });
  }

  confirmReject(progress: Progress, activityId: number): void {
    const comentario = this.rejectComment().trim();
    if (!comentario) {
      this.rejectError.set('Explica qué debe corregir el integrante.');
      return;
    }
    this.review(progress, activityId, 'rechazado', comentario);
  }
}

/** AAAA-MM-DD según la hora local del navegador. */
function localDate(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}
