"""Assembler-Dialekte als Daten: Befehle nach Kategorie, Direktiven, Systemmakros und Aufrufkonvention.

Die Engine (``parse.py``) kennt keinen Befehlsnamen; sie fragt den Dialekt, ob eine Operation ein Sprung, ein
Unterprogrammaufruf, ein Rücksprung oder eine Direktive ist. Ein neuer Dialekt (BS2000-Assembler, z/VSE) ist ein
weiterer ``Dialect``-Eintrag in ``DIALECTS``; alles, was nicht Befehl oder Direktive ist, gilt als Makroaufruf.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


@dataclass(frozen=True)
class Dialect:
    name: str
    # Sprünge: Ziel als erster Operand (erweiterte Mnemonics), als Operand nach der Maske, nach dem Zählregister
    # oder als dritter Operand (Index-Sprünge); Vergleichen-und-Springen per Muster, Ziel als letzter Operand.
    branch_first: frozenset[str]
    unconditional: frozenset[str]
    branch_mask: frozenset[str]
    branch_count: frozenset[str]
    branch_index: frozenset[str]
    compare_branch: re.Pattern[str]
    # Weitere Befehlsfamilien mit Bedingungs-Suffix (``LOCE``, ``STOCNE``), die keine Sprünge sind.
    suffixed_instructions: re.Pattern[str]
    no_branch: frozenset[str]  # ``NOP``-Formen: sehen aus wie Sprünge, verzweigen aber nie
    # Sprung über ein Register: ``BR R14`` ist der Rücksprung der Standard-Aufrufkonvention.
    branch_register: frozenset[str]
    branch_register_mask: frozenset[str]
    # Unterprogrammaufruf mit Rückkehr: Ziel als Marke (``BAL R14,SUB``) oder im Register (``BALR R14,R15``).
    link_label: frozenset[str]
    link_register: frozenset[str]
    return_register: int
    # Befehle, die ein Register mit einer Adresskonstante laden (``L R15,=V(PROG)``).
    load_address: frozenset[str]
    # Befehle, die keinen Registerinhalt ändern (für die Verfolgung geladener V-Konstanten).
    keeps_registers: re.Pattern[str]
    instructions: frozenset[str]
    directives: frozenset[str]
    sections: frozenset[str]  # beginnen oder setzen einen ausführbaren Abschnitt fort
    data_sections: frozenset[str]  # Datenstrukturen ohne Code (Dummy-Abschnitte)
    storage: frozenset[str]  # DS/DC
    conditional_assembly: frozenset[str]
    # Systemmakros: Kategorie (z. B. ``zos``, ``cics``) für die Kennzeichnung als externes Ziel.
    system_macros: dict[str, str]
    system_macro_prefixes: tuple[tuple[str, str], ...]
    # Makros, die Daten statt Code erzeugen (DCB, ACB): ihr Name ist ein Feld, keine Marke im Code.
    data_macros: frozenset[str]
    # Aufrufmakros: Ziel per Schlüsselwort (``LINK EP=PROG``) oder als erster Operand (``CALL PROG``).
    call_keyword: dict[str, str]
    call_positional: dict[str, str]
    returns: frozenset[str]  # Makros, die das Programm verlassen

    def is_instruction(self, operation: str) -> bool:
        return (
            operation in self.instructions
            or bool(self.compare_branch.match(operation))
            or bool(self.suffixed_instructions.match(operation))
        )

    def system_macro_category(self, name: str) -> str | None:
        upper = name.upper()
        return self.system_macros.get(upper) or next(
            (
                category
                for prefix, category in self.system_macro_prefixes
                if upper.startswith(prefix)
            ),
            None,
        )


_CONDITIONS = "E NE H L NH NL M NM P NP O NO Z NZ"
_BRANCH_FIRST = _words(
    "B NOP J JNOP BRU BRUL JLU JLNOP "
    + " ".join(f"B{c} J{c} BR{c} BR{c}L JL{c}" for c in _CONDITIONS.split())
)
_BRANCH_REGISTER = _words("BR NOPR " + " ".join(f"B{c}R" for c in _CONDITIONS.split()))

# Allgemeine Befehle der z/Architecture, wie sie in Anwendungsprogrammen vorkommen. Was hier fehlt, liest die
# Engine als Makroaufruf; die Kante bleibt dann unaufgelöst und wird nicht erfunden.
_HLASM_INSTRUCTIONS = _words(
    """
    A AD ADR AE AER AFI AG AGF AGFI AGFR AGHI AGHIK AGR AGRK AGSI AH AHI AHIK AHY AL ALC ALCG ALCGR ALCR ALFI
    ALG ALGF ALGFI ALGFR ALGHSIK ALGR ALGRK ALHSIK ALR ALRK ALSI ALY AP AR ARK ASI AU AUR AW AWR AXR AY
    BAKR BAL BALR BAS BASR BASSM BC BCR BCT BCTG BCTGR BCTR BRAS BRASL BRC BRCL BRCT BRCTG BRXH BRXHG BRXLE
    BRXLG BSM BXH BXHG BXLE BXLEG
    C CD CDR CDS CDSG CDSY CE CER CFI CG CGF CGFI CGFR CGH CGHI CGHSI CGR CH CHHSI CHI CHSI CHY CL CLC CLCL
    CLCLE CLCLU CLFHSI CLFI CLG CLGF CLGFI CLGFR CLGHSI CLGR CLHHSI CLI CLIY CLM CLMH CLMY CLR CLST CLY CP
    CPYA CR CS CSG CSY CU CUSE CVB CVBG CVBY CVD CVDG CVDY CY
    D DD DDR DE DER DL DLG DLGR DLR DP DR DSG DSGF DSGFR DSGR DXR
    EAR ED EDMK EPAR EREG EREGG ESAR EX EXRL
    HDR HER IAC IC ICM ICMH ICMY ICY IIHF IIHH IIHL IILF IILH IILL IPK IPM ISKE IVSK
    JAS JASL JC JCT JCTG JXH JXHG JXLE JXLEG
    L LA LAE LAEY LAM LAMY LARL LAY LB LBR LCDR LCER LCGFR LCGR LCR LCTL LCTLG LD LDE LDER LDR LDY LE LER LEY
    LG LGB LGBR LGF LGFI LGFR LGFRL LGH LGHI LGHR LGHRL LGR LGRL LH LHI LHR LHRL LHY LLC LLCR LLGC LLGCR LLGF
    LLGFR LLGFRL LLGH LLGHR LLGHRL LLGT LLGTR LLH LLHR LLHRL LLIHF LLIHH LLIHL LLILF LLILH LLILL LM LMD LMG
    LMH LMY LNDR LNER LNGFR LNGR LNR LOC LOCG LOCGR LOCR LPDR LPER LPGFR LPGR LPR LPSW LPSWE LR LRA LRAG
    LRAY LRL LRV LRVG LRVGR LRVH LRVR LT LTDR LTER LTG LTGF LTGFR LTGR LTR LURA LY
    M MD MDR ME MER MGHI MH MHI MHY ML MLG MLGR MLR MP MR MS MSFI MSG MSGF MSGFI MSGFR MSGR MSR MSY MVC
    MVCDK MVCIN MVCK MVCL MVCLE MVCLU MVCOS MVCP MVCS MVCSK MVGHI MVHHI MVHI MVI MVIY MVN MVO MVST MVZ MXR
    N NC NG NGR NGRK NI NIHF NIHH NIHL NILF NILH NILL NIY NR NRK NY
    O OC OG OGR OGRK OI OIHF OIHH OIHL OILF OILH OILL OIY OR ORK OY
    PACK PACKA PACKU PC PFD PFDRL PKA PKU PLO PR PT PTLB
    RISBG RISBGN RLL RLLG RNSBG ROSBG RXSBG
    S SAC SAR SCK SD SDR SE SER SG SGF SGFR SGR SGRK SH SHY SL SLA SLAG SLB SLBG SLBGR SLBR SLDA SLDL SLFI
    SLG SLGF SLGFI SLGFR SLGR SLGRK SLL SLLG SLLK SLR SLRK SLY SP SPKA SPM SR SRA SRAG SRAK SRDA SRDL SRK SRL
    SRLG SRLK SRP SRST SRSTU SSAR SSKE SSM ST STAM STAMY STC STCK STCKE STCKF STCM STCMH STCMY STCTG STCTL
    STCY STD STDY STE STEY STG STGRL STH STHRL STHY STM STMG STMH STMY STOC STOCG STPT STPX STRL STRV STRVG
    STRVH STY SU SUR SVC SW SWR SXR SY
    TAM TAR TM TMH TMHH TMHL TML TMLH TMLL TMY TP TR TRE TROO TROT TRT TRTO TRTR TRTT TS TSCH
    UNPK UNPKA UNPKU UPT X XC XG XGR XGRK XI XIY XR XRK XY ZAP
    ADB ADBR AEB AEBR CDB CDBR CEB CEBR DDB DDBR DEB DEBR LDEB LDEBR LEDBR MDB MDBR MEEB MEEBR SDB SDBR SEB
    SEBR SQDB SQDBR CDFBR CFDBR CDGBR CGDBR LDGR LGDR
    """
)
_HLASM_DIRECTIVES = _words(
    """
    ACONTROL ADATA AEJECT AINSERT ALIAS AMODE ANOP AREAD ASPACE CATTR CCW CCW0 CCW1 CEJECT CNOP COM COPY CSECT
    CXD DC DROP DS DSECT DXD EJECT END ENTRY EQU EXITCTL EXTRN ICTL ISEQ LOCTR LTORG MACRO MEND MEXIT MNOTE
    OPSYN ORG POP PRINT PUNCH PUSH REPRO RMODE RSECT SPACE START TITLE USING WXTRN XATTR
    """
)
_HLASM_CONDITIONAL = _words("ACTR AGO AIF GBLA GBLB GBLC LCLA LCLB LCLC SETA SETB SETC SETAF SETCF")

_ZOS_MACROS = _words(
    """
    ABEND ATTACH ATTACHX BLDL CALL CHAP CHECK CLOSE DCB DCBD DCBE DELETE DEQ DETACH DOM ENQ ESPIE ESTAE ESTAEX
    EXCP EXLST FREEMAIN FREEPOOL GET GETMAIN GETPOOL IDENTIFY LINK LINKX LOAD NOTE OPEN POINT POST PUT PUTX
    READ RETURN SAVE SETRP SNAP SNAPX SPIE STAE STIMER STIMERM STORAGE SYNADAF SYNADRLS TIME TTIMER WAIT
    WRITE WTO WTOR XCTL XCTLX YREGS CVT IHAPSA IHAASCB IHAASVT IKJTCB IEZDEB IHADCB IHAECB IEFJFCBN
    ASMDREG EQUREGS SYSSTATE IEABRC IEAMETR IEAVPSE IEATDUMP DYNALLOC DEVTYPE RDJFCB TCLEARQ
    """
)
_VSAM_MACROS = _words("ACB RPL GENCB MODCB SHOWCB TESTCB ERASE ENDREQ IFGACB IFGRPL VERIFY")
# Strukturierte Programmierung aus dem HLASM Toolkit: Blocksteuerung statt Sprüngen, Makros aus ASMMSP.
_STRUCTURED_MACROS = _words(
    """
    IF ELSE ELSEIF ENDIF DO ENDDO DOEXIT ASMLEAVE ITERATE SELECT WHEN OTHRWISE ENDSEL CASENTRY CASE ENDCASE
    STRTSRCH ORELSE ENDLOOP EXITIF ENDSRCH
    """
)

HLASM = Dialect(
    name="hlasm",
    branch_first=_BRANCH_FIRST,
    unconditional=_words("B J BRU BRUL JLU"),
    branch_mask=_words("BC BRC BRCL JC"),
    branch_count=_words("BCT BCTG BRCT BRCTG JCT JCTG"),
    branch_index=_words("BXH BXHG BXLE BXLEG BRXH BRXHG BRXLE BRXLG JXH JXHG JXLE JXLEG"),
    compare_branch=re.compile(
        r"^(?:CRJ|CGRJ|CIJ|CGIJ|CLRJ|CLGRJ|CLIJ|CLGIJ|CRB|CGRB|CIB|CGIB|CLRB|CLGRB|CLIB|CLGIB)"
        r"(?:E|NE|H|L|NH|NL|LH|HE|LE)?$"
    ),
    suffixed_instructions=re.compile(
        r"^(?:LOC|LOCG|LOCR|LOCGR|STOC|STOCG)(?:E|NE|H|L|NH|NL|O|NO|Z|NZ|M|NM|P|NP)$"
    ),
    no_branch=_words("NOP NOPR JNOP JLNOP"),
    branch_register=_BRANCH_REGISTER,
    branch_register_mask=_words("BCR"),
    link_label=_words("BAL BAS BRAS BRASL JAS JASL"),
    link_register=_words("BALR BASR BASSM"),
    return_register=14,
    load_address=_words("L LG LY LGF LLGT"),
    keeps_registers=re.compile(
        r"^(?:ST|C|TM|MV|CL|B|J|EX|N[CI]|O[CI]|X[CI]|TR|ED|PACK|UNPK|ZAP|AP|SP|MP|DP|SRP)"
    ),
    instructions=_HLASM_INSTRUCTIONS | _BRANCH_FIRST | _BRANCH_REGISTER,
    directives=_HLASM_DIRECTIVES,
    sections=_words("CSECT RSECT START LOCTR COM"),
    data_sections=_words("DSECT DXD"),
    storage=_words("DS DC"),
    conditional_assembly=_HLASM_CONDITIONAL,
    system_macros={
        **dict.fromkeys(_ZOS_MACROS, "zos"),
        **dict.fromkeys(_VSAM_MACROS, "vsam"),
        **dict.fromkeys(_STRUCTURED_MACROS, "hlasm_toolkit"),
    },
    system_macro_prefixes=(
        ("DFH", "cics"),
        ("CMQ", "mq"),
        ("DSN", "db2"),
        ("CEE", "language_environment"),
    ),
    data_macros=_words(
        "DCB DCBE ACB RPL EXLST DCBD IHADCB IFGACB IFGRPL YREGS CVT IHAPSA DFHEISTG"
    ),
    call_keyword={
        "LINK": "link",
        "LINKX": "link",
        "XCTL": "xctl",
        "XCTLX": "xctl",
        "LOAD": "load",
        "ATTACH": "attach",
        "ATTACHX": "attach",
    },
    call_positional={"CALL": "call_macro"},
    returns=_words("RETURN ABEND DFHEIRET"),
)

DIALECTS: dict[str, Dialect] = {HLASM.name: HLASM}
DEFAULT_DIALECT = HLASM.name


def dialect_named(name: str | None) -> Dialect:
    return DIALECTS.get((name or DEFAULT_DIALECT).lower(), HLASM)
