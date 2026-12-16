       IDENTIFICATION DIVISION.
       PROGRAM-ID. KTOANZ.
      * Codena-Testfixture: openUTM-Dialogteilprogramm (selbst verfasst).
       ENVIRONMENT DIVISION.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           COPY KCOPC.
       01  W-FOLGE-TAC           PIC X(8) VALUE "KTOAEN".
       01  W-DRUCKER             PIC X(8) VALUE "DRUCK01".
       LINKAGE SECTION.
           COPY KCKBC.
           COPY KCPAC.
       01  NB.
           05 NB-TAC             PIC X(8).
           05 NB-KONTO           PIC X(10).
           05 NB-TEXT            PIC X(62).
       PROCEDURE DIVISION USING KCKBC KCSPAB NB.
       ANFANG.
           MOVE INIT     TO KCOP.
           MOVE 80       TO KCLKBPRG.
           CALL "KDCS" USING KCPAC.
       NACHRICHT-LESEN.
           MOVE MGET     TO KCOP.
           MOVE "*KTOFMT" TO KCMF.
           CALL "KDCS" USING KCPAC NB.
       SICHERN.
           MOVE PTDA     TO KCOP.
           MOVE "KTOTLS" TO KCRN.
           CALL "KDCS" USING KCPAC NB.
           MOVE SPUT     TO KCOP.
           MOVE "GB"     TO KCOM.
           MOVE "KTOGSSB" TO KCRN.
           CALL "KDCS" USING KCPAC NB.
       DRUCKEN.
           MOVE FPUT     TO KCOP.
           MOVE "NE"     TO KCOM.
           MOVE W-DRUCKER TO KCRN.
           CALL "KDCS" USING KCPAC NB-TEXT.
       ANTWORT.
           MOVE MPUT     TO KCOP.
           MOVE "NE"     TO KCOM.
           MOVE SPACES   TO KCRN.
           MOVE "*KTOFMT" TO KCMF.
           CALL "KDCS" USING KCPAC NB.
       WEITER.
           MOVE PEND     TO KCOP.
           MOVE "PR"     TO KCOM.
           MOVE "KTOAEN" TO KCRN.
           CALL "KDCS" USING KCPAC.
       ENDE.
           MOVE PEND     TO KCOP.
           MOVE "RE"     TO KCOM.
           MOVE W-FOLGE-TAC TO KCRN.
           PERFORM KDCS-AUFRUF.
           EXIT PROGRAM.
       KDCS-AUFRUF.
           CALL "KDCS" USING KCPAC.
