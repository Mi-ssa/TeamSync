export interface Activity {
  id: number;
  proyecto_id: number;
  responsable_id: number;
  nombre: string;
  descripcion: string | null;
  /** null mientras se vota si el líder decidió no mostrar su propuesta. */
  puntos_acordados: number | null;
  estado: 'votacion' | 'pendiente' | 'completada';
  fase: number;
  votos_emitidos: number;
  votos_requeridos: number;
  mi_voto: number | null;
  /** Fecha límite de entrega (AAAA-MM-DD) o null. */
  fecha_limite: string | null;
  propuesta_visible: boolean;
  creado_en: string;
}

/** Agradecimiento de un compañero por un avance aprobado (no suma puntos). */
export interface ProgressThanks {
  id: number;
  de_usuario_id: number;
  de_nombre: string;
  mensaje: string;
  creado_en: string;
}

/** Agradecimiento recibido: solo lo ve quien lo recibió. */
export interface ReceivedThanks {
  id: number;
  de_nombre: string;
  mensaje: string;
  actividad_nombre: string;
  creado_en: string;
}

export interface MyThanks {
  total: number;
  agradecimientos: ReceivedThanks[];
}

export interface Progress {
  id: number;
  actividad_id: number;
  usuario_id: number;
  descripcion: string;
  url_evidencia: string | null;
  estado: 'pendiente' | 'aprobado' | 'rechazado';
  comentario_revision: string | null;
  creado_en: string;
  revisado_en: string | null;
  agradecimientos: ProgressThanks[];
}
