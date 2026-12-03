import { expect, it } from 'vitest';
import { checksFromText, checksToText } from './evalTypes';

it('turns the line-based form into checks and back, ignoring empty lines and malformed citations', () => {
  const checks = checksFromText({ all: 'ZAHLUNG\n\n BBG ', any: '', noClaim: ' ', cites: 'src/RENTE.cbl:120-140\nkaputt\nsrc/A.cbl:7' });
  expect(checks).toEqual({ answer_all: ['ZAHLUNG', 'BBG'], cites: [{ file: 'src/RENTE.cbl', lines: [120, 140] }, { file: 'src/A.cbl', lines: [7, 7] }] });
  expect(checksToText(checks)).toEqual({ all: 'ZAHLUNG\nBBG', any: '', noClaim: '', cites: 'src/RENTE.cbl:120-140\nsrc/A.cbl:7-7' });
});
