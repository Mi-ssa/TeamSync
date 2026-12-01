import { Component, ElementRef, HostListener, inject, input, signal } from '@angular/core';

let siguienteId = 0;

/**
 * Punto de ayuda: un botón «?» que explica un concepto de TeamSync.
 * Se abre al pasar el mouse, al enfocarlo con el teclado o al tocarlo (en celular),
 * y se cierra con Escape o al tocar fuera.
 */
@Component({
  selector: 'app-help-tip',
  standalone: true,
  template: `
    <span class="help-tip" [class.help-open]="open()">
      <button
        type="button"
        class="help-tip-button"
        [attr.aria-label]="'Ayuda: ' + label()"
        [attr.aria-expanded]="open()"
        [attr.aria-describedby]="id"
        (click)="toggle($event)"
      >?</button>
      <span class="help-tip-bubble" role="tooltip" aria-hidden="true" [id]="id">{{ text() }}</span>
    </span>
  `,
})
export class HelpTipComponent {
  readonly text = input.required<string>();
  readonly label = input('¿Qué significa esto?');
  readonly open = signal(false);
  readonly id = `help-tip-${++siguienteId}`;
  private readonly host = inject(ElementRef<HTMLElement>);

  toggle(event: Event): void {
    event.preventDefault();
    event.stopPropagation();
    this.open.update((value) => !value);
  }

  @HostListener('document:click', ['$event'])
  closeOutside(event: Event): void {
    if (this.open() && !this.host.nativeElement.contains(event.target as Node)) {
      this.open.set(false);
    }
  }

  @HostListener('document:keydown.escape')
  close(): void {
    this.open.set(false);
  }
}
