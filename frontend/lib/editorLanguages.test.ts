import { describe, expect, it, vi } from 'vitest';
import { detectLanguage, registerAssemblerLanguage } from './editorLanguages';

describe('editor languages', () => {
  it('maps assembler sources and macro members to the assembler grammar', () => {
    expect(detectLanguage('app/asm/COBDATFT.asm')).toBe('assembler');
    expect(detectLanguage('app/maclib/ASMWAIT.mac')).toBe('assembler');
    expect(detectLanguage('src/PROG.MLC')).toBe('assembler');
    expect(detectLanguage('app/cbl/CBACT01C.cbl')).toBe('cobol');
  });

  it('registers the assembler grammar once', () => {
    const languages: { id: string }[] = [];
    const monaco = {
      languages: {
        getLanguages: () => languages,
        register: vi.fn((language: { id: string }) => languages.push(language)),
        setMonarchTokensProvider: vi.fn(),
      },
    };
    registerAssemblerLanguage(monaco as never);
    registerAssemblerLanguage(monaco as never);
    expect(monaco.languages.register).toHaveBeenCalledTimes(1);
    expect(monaco.languages.setMonarchTokensProvider).toHaveBeenCalledWith('assembler', expect.any(Object));
  });
});
