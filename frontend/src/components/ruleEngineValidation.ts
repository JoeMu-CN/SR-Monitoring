import type {RuleEngineDimensionDraft} from './RuleEngineContext';

/** 维度草稿校验结果（v2 只保留匹配柱非空；两轴参数由控件约束）。 */
export interface RuleEngineDraftValidation {
  severityOutOfRange: string[];
  associationOutOfRange: string[];
  thresholdOrderInvalid: boolean;
  thresholdOutOfRange: Array<'p1' | 'p2' | 'p3'>;
  matchColumnsEmpty: boolean;
  messages: string[];
}

/** v2 前端即时校验：至少保留一个匹配柱。 */
export function validateDimensionDraft(
  draft: RuleEngineDimensionDraft,
): RuleEngineDraftValidation {
  const matchColumnsEmpty = draft.matchColumns.length === 0;
  return {
    severityOutOfRange: [],
    associationOutOfRange: [],
    thresholdOrderInvalid: false,
    thresholdOutOfRange: [],
    matchColumnsEmpty,
    messages: matchColumnsEmpty ? ['至少保留一个匹配柱，不能全部取消'] : [],
  };
}
