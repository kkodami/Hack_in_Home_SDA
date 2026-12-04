import type { CalcStep, ProcessStep, StepAnalysis } from '../api/types';
import type { StepDraft } from '../lib/scenario';

/** Всё, что нужно для отображения одного этапа в схеме, списке и панели. */
export interface StepView {
  index: number;
  step: ProcessStep;
  analysis: StepAnalysis | undefined;
  calc: CalcStep | undefined;
  draft: StepDraft | undefined;
  hasError: boolean;
  /** Главное узкое место — по полю сервера steps[].main_bottleneck / verdict.main_bottleneck_step_id. */
  isBottleneck: boolean;
  globalFactor: boolean;
}

export interface Scale {
  /** Максимум (активное + ожидание) среди этапов обоих состояний — общий масштаб шкал. */
  max: number;
}

export function barParts(processing: number, waiting: number, scale: Scale): { a: number; w: number } {
  if (!(scale.max > 0)) return { a: 0, w: 0 };
  return { a: (Math.max(0, processing) / scale.max) * 100, w: (Math.max(0, waiting) / scale.max) * 100 };
}
