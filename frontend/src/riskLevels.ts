import type {RiskLevel} from './types';

/**
 * P1–P4 中文名的唯一来源。
 *
 * 为什么集中：等级名曾在列表筛选、总览 KPI、地图图例、详情弹窗和规则引擎里各自硬编码，
 * 同一个 P1 出现「严重」「重大风险」「高危预警」多种叫法。任何界面、导出、助手文案都必须
 * 引用本模块，禁止再写内联中文字面量；新增等级语义色也只认这里的中文名。
 *
 * 口径依据 DESIGN.md「风险色专用规则」（P1 警报红仅用于重大风险）。
 */
export const RISK_LEVEL_NAMES: Record<RiskLevel, string> = {
  P1: '重大风险',
  P2: '高风险',
  P3: '中风险',
  P4: '低风险',
};

/** 只取中文名，如「重大风险」。 */
export const riskLevelName = (level: RiskLevel): string => RISK_LEVEL_NAMES[level];

/** 等级码 + 中文名，如「P1 重大风险」；用于筛选下拉、概览卡与图例。 */
export const riskLevelLabel = (level: RiskLevel): string => `${level} ${RISK_LEVEL_NAMES[level]}`;
