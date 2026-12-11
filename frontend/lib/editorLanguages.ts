/** Editor-Sprachen: Dateiendung → Monaco-Sprache und eigene Monarch-Grammatiken für Sprachen, die Monaco nicht
 * mitbringt (Assembler). COBOL registriert die Arbeitsfläche weiterhin selbst. */
import type * as Monaco from 'monaco-editor';

/** Map the ingestion language families to Monaco ids.  This is deliberately
 * independent from the COBOL parser: a Java repository commonly contains
 * XSLT, JSP and launch scripts as first-class, navigable source files. */
export const detectLanguage = (filename: string | null) => {
  if (!filename) return 'text';
  const ext = filename.split('.').pop()?.toLowerCase();
  switch(ext) {
    case 'py':
    case 'pyw': return 'python';
    case 'cob':
    case 'cbl':
    case 'cpy':
    case 'dcl': return 'cobol';
    case 'asm':
    case 'hlasm':
    case 'mlc':
    case 'mac': return 'assembler';
    case 'js':
    case 'jsx':
    case 'mjs':
    case 'cjs': return 'javascript';
    case 'ts':
    case 'tsx':
    case 'mts':
    case 'cts': return 'typescript';
    case 'json': return 'json';
    case 'md': return 'markdown';
    case 'html': return 'html';
    case 'htm':
    case 'xhtml':
    case 'jsp':
    case 'jspx':
    case 'jspf':
    case 'tag':
    case 'tagx': return 'html';
    case 'xml':
    case 'xsd':
    case 'wsdl':
    case 'xjb':
    case 'xsl':
    case 'xslt': return 'xml';
    case 'properties': return 'ini';
    case 'ddl':
    case 'sql': return 'sql';
    case 'css': return 'css';
    case 'sh': return 'shell';
    case 'bash':
    case 'zsh':
    case 'fish': return 'shell';
    case 'yml':
    case 'yaml': return 'yaml';
    case 'java':
    // Groovy hat im Editor keine eigene Grammatik; die Java-Hervorhebung passt syntaktisch am besten.
    case 'groovy':
    case 'gvy': return 'java';
    case 'c': return 'c';
    case 'cpp':
    case 'cc':
    case 'cxx':
    case 'hxx':
    case 'h':
    case 'hpp': return 'cpp';
    case 'cs': return 'csharp';
    default: return 'text';
  }
};

/** HLASM-Spaltenformat: Name ab Spalte 1, Kommentarzeilen mit `*` bzw. `.*`, Literale `C'…'`, `X'…'`. */
export function registerAssemblerLanguage(monaco: typeof Monaco | null | undefined): void {
  if (!monaco?.languages || monaco.languages.getLanguages().some(lang => lang.id === 'assembler')) return;
  monaco.languages.register({ id: 'assembler' });
  monaco.languages.setMonarchTokensProvider('assembler', {
    ignoreCase: true,
    defaultToken: '',
    directives: [
      'CSECT', 'RSECT', 'DSECT', 'START', 'END', 'ENTRY', 'EXTRN', 'WXTRN', 'USING', 'DROP', 'DS', 'DC', 'EQU',
      'ORG', 'LTORG', 'COPY', 'MACRO', 'MEND', 'MEXIT', 'AMODE', 'RMODE', 'AIF', 'AGO', 'ANOP', 'SETA', 'SETB',
      'SETC', 'GBLA', 'GBLB', 'GBLC', 'LCLA', 'LCLB', 'LCLC', 'PRINT', 'TITLE', 'EJECT', 'SPACE', 'CNOP', 'LOCTR',
    ],
    tokenizer: {
      // Eine Zeile: Name, Operation, Operanden (bis zum ersten Leerzeichen außerhalb eines Literals), Bemerkung.
      root: [
        [/^\.?\*.*$/, 'comment'],
        [
          /^(\S*)(\s+)([A-Za-z@#$&][\w@#$&]*)(\s*)((?:[^\s']|'[^']*')*)(.*)$/,
          [
            'type.identifier',
            '',
            { cases: { '@directives': 'keyword', '@default': 'keyword.operator' } },
            '',
            'identifier',
            'comment',
          ],
        ],
      ],
    },
  });
}
