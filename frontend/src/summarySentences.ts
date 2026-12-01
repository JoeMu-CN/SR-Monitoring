/**
 * 摘要按中文句末标点拆条。
 *
 * 供应商画像类事件的摘要常把司法、行政处罚、人员变更与口径提示写成一段；
 * 整段交给浏览器只会在页面上糊成一块。按「。；！？」断句后逐条渲染，
 * 能让读者先看到事实边界。拆条只切分原文、不改写措辞：每段保留自身标点，
 * 无标点的短摘要原样返回单条。
 */
const SENTENCE_BOUNDARY = /(?<=[。；！？])/u;

export const splitSummarySentences = (text: string): readonly string[] => {
  const trimmed = text.trim();
  if (trimmed === '') return [];
  const parts = trimmed
    .split(SENTENCE_BOUNDARY)
    .map((part) => part.trim())
    .filter((part) => part !== '');
  return parts.length > 1 ? parts : [trimmed];
};
