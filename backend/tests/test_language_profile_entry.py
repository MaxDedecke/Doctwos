"""Einstieg und Namensrang kommen aus dem Sprachprofil, nicht aus Typlisten im Server."""

from codena_models.language_profile import (
    ASSEMBLER,
    COBOL,
    JAVA,
    JCL,
    LOCAL_DATA_TYPES,
    UNIT_ROUTINE_TYPES,
    UNIT_TYPES,
    symbol_rank,
)


def test_units_and_entry_routines_per_language():
    assert COBOL.ordered and COBOL.entry_routine_types == {"paragraph"}
    assert "program" in COBOL.unit_types
    assert not JAVA.ordered and JAVA.entry_routine_types == {"method"}
    assert JAVA.main_routine(
        "main",
        "src/App.java",
        {"modifiers": ["public", "static"], "return_type": "void", "parameter_types": ["String[]"]},
    )
    assert not JAVA.main_routine("main", "src/App.java", {"modifiers": ["public"]})
    # Assembler gibt nichts eigens an: aufrufbare Container sind Einheiten, alle Marken mögliche Einstiege.
    assert ASSEMBLER.unit_types == {"asm_section"}
    assert ASSEMBLER.entry_routine_types == ASSEMBLER.routines
    assert not JCL.unit_types and "jcl_job" not in UNIT_TYPES
    assert {"paragraph", "method", "asm_routine", "asm_section"} <= UNIT_ROUTINE_TYPES
    assert "jcl_step" not in UNIT_ROUTINE_TYPES


def test_symbol_rank_prefers_units_and_entry_routines_over_data():
    for name in ("program", "paragraph", "method", "asm_section", "asm_entry", "asm_routine"):
        assert symbol_rank(name) == 0, name
    for name in ("section", "constructor", "class", "asm_dsect"):
        assert symbol_rank(name) == 1, name
    for name in ("data_item", "field", "asm_field"):
        assert symbol_rank(name) == 2, name
    # Lokale Daten und Sprachen ohne ausführbare Einheit: keine Vorliebe.
    assert LOCAL_DATA_TYPES == {"local_variable", "parameter", "record_component"}
    for name in ("parameter", "jcl_step", "sched_job", "compilation_unit", None):
        assert symbol_rank(name) is None, name
