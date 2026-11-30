import { AbstractControl, ValidationErrors, ValidatorFn } from '@angular/forms';

/** Mismas reglas que el servidor (server/app/validacion.py), para avisar antes de enviar. */

const LETRA = /\p{L}/u;

/** Rechaza textos que solo tienen espacios. */
export const noBlank: ValidatorFn = (control: AbstractControl): ValidationErrors | null => {
  const value = control.value;
  return typeof value === 'string' && value.length > 0 && value.trim().length === 0 ? { blank: true } : null;
};

/** El texto debe incluir al menos una letra (no solo números o símbolos). */
export const hasLetter: ValidatorFn = (control: AbstractControl): ValidationErrors | null => {
  const value = control.value;
  return typeof value === 'string' && value.trim() && !LETRA.test(value) ? { letter: true } : null;
};

/** Contraseña: letras combinadas con al menos un número o símbolo y no demasiado repetitiva. */
export const strongPassword: ValidatorFn = (control: AbstractControl): ValidationErrors | null => {
  const value: string = control.value ?? '';
  if (!value) {
    return null;
  }
  const hasNonLetter = [...value].some((c) => !LETRA.test(c));
  if (!LETRA.test(value) || !hasNonLetter) {
    return { mix: true };
  }
  if (new Set(value).size < 4) {
    return { weak: true };
  }
  return null;
};

export const MAX_PUNTOS = 1000;
