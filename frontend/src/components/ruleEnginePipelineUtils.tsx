import React from 'react';
import {motion, type MotionProps} from 'motion/react';
import type {LucideIcon} from 'lucide-react';

/** 规则引擎轨迹共用的防御式解析与阶段外壳（从旧流水线组件抽出）。 */

export function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

export function asText(value: unknown, fallback = ''): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return fallback;
}

export function asNumber(value: unknown, fallback = 0): number {
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function asOptionalNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null;
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function formatMoment(value: unknown): string {
  const text = asText(value);
  if (!text) return '时间未披露';
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return '时间未披露';
  return date.toLocaleString('zh-CN', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** 减少动效时返回空 props：motion 组件完全静止，也不会留下任何 transform 内联样式。 */
export function entranceMotion(reduceMotion: boolean, delay = 0): MotionProps {
  return reduceMotion
    ? {}
    : {
        initial: {opacity: 0, y: 8},
        animate: {opacity: 1, y: 0},
        transition: {duration: 0.22, ease: 'easeOut', delay},
      };
}

export function drawMotion(reduceMotion: boolean): MotionProps {
  return reduceMotion
    ? {}
    : {
        initial: {pathLength: 0},
        animate: {pathLength: 1},
        transition: {duration: 0.35, ease: 'easeOut'},
      };
}

export interface StageShellProps {
  stageId: string;
  label: string;
  icon: LucideIcon;
  reduceMotion: boolean;
  delay: number;
  isLast: boolean;
  children: React.ReactNode;
}

export const StageShell: React.FC<StageShellProps> = ({
  stageId,
  label,
  icon: Icon,
  reduceMotion,
  delay,
  isLast,
  children,
}) => (
  <li
    data-stage={stageId}
    data-testid={`rule-engine-pipeline-stage-${stageId}`}
    className="relative flex gap-3 sm:gap-4"
  >
    <div className="flex w-7 shrink-0 flex-col items-center" aria-hidden="true">
      <motion.span
        {...entranceMotion(reduceMotion, delay)}
        className="flex h-7 w-7 items-center justify-center rounded-full border border-[#185fa5]/30 bg-blue-50 text-[#007aff] dark:border-blue-400/30 dark:bg-slate-800 dark:text-blue-300"
      >
        <Icon className="h-3.5 w-3.5" />
      </motion.span>
      {!isLast && (
        <svg
          viewBox="0 0 2 100"
          preserveAspectRatio="none"
          className="w-0.5 flex-1"
          aria-hidden="true"
        >
          <motion.line
            x1="1"
            y1="0"
            x2="1"
            y2="100"
            strokeWidth="2"
            strokeLinecap="round"
            className="stroke-slate-200 dark:stroke-slate-700"
            {...drawMotion(reduceMotion)}
          />
        </svg>
      )}
    </div>
    <div
      data-stage-body
      className="min-w-0 flex-1 space-y-1.5 break-words rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900"
    >
      <p className="text-[11px] font-bold tracking-wide text-[#007aff] dark:text-blue-300">
        {label}
      </p>
      {children}
    </div>
  </li>
);
