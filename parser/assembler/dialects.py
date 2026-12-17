"""Assembler-Dialekte als Daten: Befehle nach Kategorie, Direktiven, Systemmakros und Aufrufkonvention.

Die Engine (``parse.py``) kennt keinen Befehlsnamen; sie fragt den Dialekt, ob eine Operation ein Sprung, ein
Unterprogrammaufruf, ein Rücksprung oder eine Direktive ist. Ein neuer Dialekt (z/VSE) ist ein weiterer
``Dialect``-Eintrag in ``DIALECTS``; alles, was nicht Befehl oder Direktive ist, gilt als Makroaufruf.

Dialekte: ``hlasm`` (IBM z/OS) und ``bs2000`` (Fujitsu ASSEMBH mit BS2000-Systemmakros, openUTM und den Makros der
Strukturierten Programmierung). Ist keiner vorgegeben, wählt ``detect_dialect`` ihn an den Makroaufrufen der Datei.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


@dataclass(frozen=True)
class ModuleTable:
    """Tabelle der Folgemodule (IBM Open/Close/EOV/DADSM: ``LOAD3 … XCTLTABL ID=(LOAD3,IGG0299A,ALLOCA3,5E),SVC=032``).

    ``ID`` nennt Paare aus Marke und Modul. Ein voller Name hat ``full_length`` Zeichen; eine Kurz-ID ergibt mit
    Präfix und SVC-Nummer den Namen (``IGG`` + ``032`` + ``5E`` = ``IGG0325E``). Das Präfix steht im Namen der CSECT;
    ``IGC`` wird bei den SVCs in ``ifg_svcs`` zu ``IFG``, sonst zu ``IGG``. ``switch_marker`` wechselt von ``IFG`` auf
    ``IGG``, ``skip_marker`` ist ein leerer Eintrag."""

    keyword: str = "ID"
    svc_keyword: str = "SVC"
    svc_default: str = "019"
    short_length: int = 2
    full_length: int = 8
    switch_marker: str = "FFFF"
    skip_marker: str = "#"
    ifg_svcs: frozenset[str] = frozenset({"019", "020", "022", "023", "031", "055"})


@dataclass(frozen=True)
class ModuleTransfer:
    """Makro, das an ein Modul der Tabelle weitergibt (``IECRES LOAD,MODNM=LOAD3,BRANCH=DIRECT``).

    Das Ziel steht als Marke der Tabelle in einem der ``keywords`` oder, in Klammern, als Register; dann gilt die
    Marke, die ``selects`` (``LA R2,LOAD3``) zuvor geladen hat. Mit einem Wert aus ``returns`` unter ``mode_keyword``
    kehrt die Kontrolle zurück (Laden und Aufrufen), sonst ist es eine Weitergabe wie ``XCTL``."""

    function: str = "LOAD"
    keywords: tuple[str, ...] = ("MODNM", "MODID")
    mode_keyword: str = "BRANCH"
    returns: frozenset[str] = frozenset({"NO"})
    selects: frozenset[str] = frozenset({"LA", "LAY"})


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
    # Aufrufmakros: Art und Schlüsselwort mit dem Zielnamen (``LINK EP=PROG``, ``BIND SYMBOL=PROG``) oder Ziel als
    # erster Operand (``CALL PROG``). Ein Schlüsselwort aus ``dynamic_call_keywords`` nennt nur eine Adresse.
    call_keyword: dict[str, tuple[str, str]]
    call_positional: dict[str, str]
    returns: frozenset[str]  # Makros, die das Programm verlassen
    dynamic_call_keywords: frozenset[str] = frozenset({"EPLOC"})
    # Makro, das die Adresse des geladenen Ziels in einem Feld ablegt (``BIND SYMBOL=X,SYMBLAD=FELD``).
    load_address_keyword: dict[str, str] = field(default_factory=dict)
    # Makroaufrufe, deren Marke einen ausführbaren Abschnitt beginnt (openUTM ``ZSTRT`` erzeugt die CSECT).
    section_macros: frozenset[str] = frozenset()
    # Prozedurbeginn der Strukturierten Programmierung (``NAME @ENTR TYP=E``); Typen, die von außen aufrufbar sind.
    procedure_macro: str | None = None
    procedure_entry_types: frozenset[str] = frozenset()
    # Prozeduraufruf: ``NAME=`` intern, ``EXTNAME=`` extern, ``ADDR=`` über ein Adressfeld.
    procedure_call: str | None = None
    # openUTM-Aufruf ``ZCALL KDCS,KCPAA[,NB]`` bzw. ``ZCALL UPROG,PARM``.
    utm_call: str | None = None
    # Schlüsselwort mit dem Dateikettungsnamen in Datenmakros (``DCB DDNAME=``, ``FCB LINK=``).
    dataset_keywords: tuple[str, ...] = ("DDNAME",)
    # Makrokategorien ohne eigene Kante: Blocksteuerung statt Aufruf.
    quiet_categories: frozenset[str] = frozenset({"hlasm_toolkit"})
    # Makroaufrufe, an denen sich der Dialekt erkennen lässt (``detect_dialect``).
    markers: frozenset[str] = frozenset()
    # Speicherzugriff je Befehl und Operandenstelle (Stufe 3, ``access.py``): ``R`` liest, ``W`` schreibt, ``RW``
    # liest und schreibt, ``C`` liest zum Vergleich, ``A`` nimmt nur die Adresse, ``None`` ist Register oder Direktwert.
    storage_access: dict[str, tuple[str | None, ...]] = field(default_factory=dict)
    # Weitergabe über eine Modultabelle (IBM-Systemcode, ``XCTLTABL`` mit ``IECRES LOAD``): Makro der Tabelle und
    # Makro der Weitergabe.
    module_tables: dict[str, ModuleTable] = field(default_factory=dict)
    module_transfers: dict[str, ModuleTransfer] = field(default_factory=dict)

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


def _access(spec: tuple[str | None, ...], names: str) -> dict[str, tuple[str | None, ...]]:
    return dict.fromkeys(_words(names), spec)


# Welcher Operand eines Befehls Speicher liest oder schreibt (z/Architecture Principles of Operation). Dieselbe
# Befehlssemantik gilt für HLASM und den BS2000-Assembler; Makros fehlen hier, sie werden nie expandiert.
_STORAGE_ACCESS = {
    **_access(
        (None, "R"),
        """
        L LH LG LGF LGH LLGF LLGH LLGC LLC LLH LB LGB LT LTG LTGF LY LHY IC ICY CVB CVBY CVBG A AH AL AY AHY ALY
        AG AGF ALG ALGF ALC ALCG S SH SL SY SHY SLY SG SGF SLG SLGF SLB SLBG M MH MHY MS MSY MSG MSGF ML MLG D DL
        DLG DSG DSGF N NY NG O OY OG X XY XG LD LE LDY LEY AD AE AU AW SD SE SU SW MD ME DD DE LRV LRVG LRVH ADB
        AEB SDB SEB MDB MEEB DDB DEB LDEB
        """,
    ),
    **_access((None, "C"), "C CH CL CY CHY CLY CG CGF CGH CLG CLGF CD CE CDB CEB"),
    **_access(
        (None, "W"),
        "ST STH STC STY STHY STCY STG CVD CVDY CVDG STD STE STDY STEY STRV STRVG STRVH",
    ),
    **_access((None, "A"), "LA LAY LAE LAEY"),
    **_access((None, None, "R"), "LM LMY LMG LMH ICM ICMY ICMH LAM LAMY"),
    **_access((None, None, "C"), "CLM CLMY CLMH"),
    **_access((None, None, "W"), "STM STMY STMG STMH STCM STCMY STCMH STAM STAMY"),
    **_access((None, None, "RW"), "CS CSY CSG CDS CDSY CDSG"),
    **_access(("W", "R"), "MVC MVCIN MVN MVZ MVO PACK UNPK ZAP ED EDMK PKA PKU UNPKA UNPKU"),
    **_access(("RW", "R"), "NC OC XC TR AP SP MP DP"),
    **_access(("C", "C"), "CLC CP TRT TRTR"),
    **_access(("W", None), "MVI MVIY MVHHI MVHI MVGHI"),
    **_access(("C", None), "CLI CLIY TM TMY TP CHHSI CHSI CGHSI CLHHSI CLFHSI CLGHSI"),
    **_access(("RW", None, None), "NI NIY OI OIY XI XIY ASI AGSI ALSI ALGSI SRP"),
}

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
    storage_access=_STORAGE_ACCESS,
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
        "LINK": ("link", "EP"),
        "LINKX": ("link", "EP"),
        "XCTL": ("xctl", "EP"),
        "XCTLX": ("xctl", "EP"),
        "LOAD": ("load", "EP"),
        "ATTACH": ("attach", "EP"),
        "ATTACHX": ("attach", "EP"),
    },
    call_positional={"CALL": "call_macro"},
    returns=_words("RETURN ABEND DFHEIRET"),
    module_tables={"XCTLTABL": ModuleTable()},
    module_transfers={"IECRES": ModuleTransfer()},
    markers=_words(
        "DCB ACB RPL GETMAIN FREEMAIN STORAGE WTO WTOR LINK LINKX XCTL ATTACH ESTAE ESTAEX YREGS DFHEIENT"
    ),
)

# BS2000 Executive Macros (Handbuch „Makroaufrufe an den Ablaufteil“, Kapitel 5): nur die Makronamen.
_BS2000_MACROS = _words(
    """
    AINF ALESRV ALINF AMODE31 ARDS AREC ASHARE ASPC AUDIT BIND BKPT CDUMP CDUMP2 CHKEI CHKPRV CHKSI CLCOM CMD
    CONTXT CRYPT CSTAT CSTMP CTIME CUPAB DCSTA DELFEI DEQAR DISCO DISEI DISMP DISSI DJINF DJSI DJSIPL DPOFEI DSHARE
    DSOFEI DSPSRV DTMODE ENACO ENAEI ENAMP ENASI ENQAR ENTER ETABIT ETABLE EXIT GCCSN GEPRT GETPRGV GPARMOD GTIME
    ILEMGT ILEMIT IOSID JINF JMGDJP JMGJPAR JOBINFO JSATTCH JSDETCH JSEXPCT JSINFO JSRUNJB JSWAKE LDSLICE LEVCO
    LGOFF LKCAN LKCVT LKDEQ LKENQ LKEQU LKINF LKLSB LPOV MINF MSG7 MSG7X MSGRC MSGSHOW MSGSINIT MSGSMOD NKDINF
    NKGTYPE NSIINF NSIOPT OPCOM OPSGEN PASS PINF POSSIG RDATA RDUID RELBF RELM RELMP REQM REQMP RETCO RETRN REVNT
    RPOFEI RSOFEI SAVE SEGLD SELPRGV SETBF SETIC SEVNT SHOWMP SOLSIG SRMUINF STAMCE STXIT SUSPEND SWITCH SYSFL
    SYSTA TCHNG TERM TINF TMODE TSPRIO TSTAT TYPIO UNBIND VMGINF VPASS VSVI1 VTCSET VTSUCB WRCPT WRLST WROUT WRTRD
    CALL
    """
)
# Datenverwaltung (DMS): Dateisteuerblock, Kettung und Satzzugriff.
_BS2000_DMS_MACROS = _words(
    "FCB FILE OPEN CLOSE GET GETR PUT PUTX RELSE SETL ELIM INSRT STORE PAM FSTAT CATAL ERASE"
)
# openUTM für Assembler-Teilprogramme: Rahmen, Aufruf und Datenstrukturen (Handbuch „KDCS für Assembler“).
_UTM_MACROS = _words(
    """
    ZSTRT ZCALL ZEND KCAPROA KCATA KCKBA KCPAA KCOPA KCDFA KCINIA KCINFA KCMSGA KCDADA KCPADA KCINPA KCCFA
    """
)

BS2000 = Dialect(
    name="bs2000",
    branch_first=HLASM.branch_first,
    unconditional=HLASM.unconditional,
    branch_mask=HLASM.branch_mask,
    branch_count=HLASM.branch_count,
    branch_index=HLASM.branch_index,
    compare_branch=HLASM.compare_branch,
    suffixed_instructions=HLASM.suffixed_instructions,
    no_branch=HLASM.no_branch,
    branch_register=HLASM.branch_register,
    branch_register_mask=HLASM.branch_register_mask,
    link_label=HLASM.link_label,
    link_register=HLASM.link_register,
    return_register=14,
    load_address=HLASM.load_address,
    keeps_registers=HLASM.keeps_registers,
    instructions=HLASM.instructions,
    directives=HLASM.directives,
    sections=HLASM.sections,
    data_sections=HLASM.data_sections,
    storage=HLASM.storage,
    conditional_assembly=HLASM.conditional_assembly,
    storage_access=HLASM.storage_access,
    system_macros={
        **dict.fromkeys(_BS2000_MACROS, "bs2000"),
        **dict.fromkeys(_BS2000_DMS_MACROS, "bs2000_dms"),
        **dict.fromkeys(_UTM_MACROS, "openutm"),
    },
    system_macro_prefixes=(
        ("@", "assembh_structured"),  # Strukturierte Programmierung (@ENTR, @IF, @PASS ...)
        ("IT0", "crte"),  # Laufzeitsystem und ILCS (IT0VSA, IT0INITS)
        ("IEDT", "edt"),  # EDT-Unterprogrammschnittstelle
    ),
    data_macros=_words(
        "FCB KCAPROA KCATA KCKBA KCPAA KCOPA KCDFA KCINIA KCINFA KCMSGA KCDADA KCPADA KCINPA KCCFA IT0VSA "
        "IEDTGLCB IEDTUPCB"
    ),
    # ``CALL`` lädt im BS2000 Overlay-Segmente und ist kein Programmaufruf.
    call_keyword={"BIND": ("bind", "SYMBOL")},
    call_positional={},
    returns=_words("TERM ZEND @EXIT RETRN LGOFF EXIT"),
    dynamic_call_keywords=frozenset(),
    load_address_keyword={"BIND": "SYMBLAD"},
    section_macros=_words("ZSTRT"),
    procedure_macro="@ENTR",
    procedure_entry_types=_words("M E B"),
    procedure_call="@PASS",
    utm_call="ZCALL",
    dataset_keywords=("LINK", "LINKNAME"),
    quiet_categories=frozenset({"assembh_structured"}),
    markers=_words(
        "ZSTRT ZCALL ZEND @ENTR @PASS @EXIT TERM WROUT WRTRD WRLST RDATA GPARMOD FCB BIND TYPIO REQM RELM STXIT "
        "LGOFF KCPAA KCKBA KCOPA"
    ),
)

DIALECTS: dict[str, Dialect] = {HLASM.name: HLASM, BS2000.name: BS2000}
DEFAULT_DIALECT = HLASM.name


def dialect_named(name: str | None) -> Dialect:
    return DIALECTS.get((name or DEFAULT_DIALECT).lower(), HLASM)


def detect_dialect(operations) -> str:
    """Dialekt mit den meisten Erkennungsmakros unter den Operationen der Datei; bei Gleichstand HLASM."""
    seen = set(operations)
    best, best_score = DEFAULT_DIALECT, 0
    for dialect in DIALECTS.values():
        score = len(seen & dialect.markers)
        if score > best_score:
            best, best_score = dialect.name, score
    return best
