*---------------------------------------------------------------------
* PAYCALC: Testfall fuer den Assembler-Parser (Codena, eigener Code)
*---------------------------------------------------------------------
         MACRO
&LBL     SETRC &RC
.* Rueckgabecode setzen
&LBL     LA    15,&RC
         MEND
PAYCALC  CSECT
PAYCALC  AMODE 31
PAYCALC  RMODE ANY
         ENTRY PAYALT
         EXTRN TAXCALC
         USING PAYCALC,R12
         STM   R14,R12,12(R13)
         LR    R12,R15
         L     R15,=V(RATECALC)
         BALR  R14,R15                  CALL RATE ROUTINE
         L     R15,TAXADDR
         BASR  R14,R15
         CALL  AUDITLOG,(WORKAREA),VL
         LINK  EP=PAYPRINT,PARAM=(WORKAREA)
         BAL   R14,SUMUP
         LA    R3,10
LOOP     BAL   R14,SUMUP
         BCT   R3,LOOP
         CLC   WORKAREA(L'KEYFLD),KEYFLD
         BC    8,DONE
         CIJE  R3,0,DONE
         L     R15,OPTION
         SLL   R15,2
         B     BRTAB(R15)
BRTAB    B     DONE
         B     ERROR
DONE     SETRC 0
         EXEC CICS LINK PROGRAM('CUSTINQ')                             X
               COMMAREA(WORKAREA)
         XCTL  EP=NEXTPGM
SUMUP    AP    TOTAL,=P'1'
         BR    R14
ERROR    WTO   'PAYCALC FEHLER',                                       X
               ROUTCDE=11
         ABEND 100
PAYALT   DS    0H
         B     0(R15)
TAXADDR  DC    V(TAXCALC)
OPTION   DS    F
KEYFLD   DC    CL8'KEY'
TOTAL    DC    PL4'0'
WORKAREA DS    CL80
INFILE   DCB   DDNAME=PAYIN,DSORG=PS,MACRF=GM
         COPY  PAYREC
R3       EQU   3
R12      EQU   12
R13      EQU   13
R14      EQU   14
R15      EQU   15
         END   PAYCALC
