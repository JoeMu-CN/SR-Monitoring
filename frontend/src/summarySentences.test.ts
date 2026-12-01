import {describe, expect, it} from 'vitest';
import {splitSummarySentences} from './summarySentences';

describe('splitSummarySentences', () => {
  it('按句号与分号拆条，并保留每条自身的标点', () => {
    expect(splitSummarySentences('第一句。第二句；第三句。')).toEqual([
      '第一句。',
      '第二句；',
      '第三句。',
    ]);
  });

  it('没有句末标点时原样返回单条，不改写措辞', () => {
    expect(splitSummarySentences('  事件摘要 7  ')).toEqual(['事件摘要 7']);
  });

  it('空白摘要返回空数组', () => {
    expect(splitSummarySentences('   ')).toEqual([]);
  });
});
