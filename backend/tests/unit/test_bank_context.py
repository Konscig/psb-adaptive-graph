from app.services.snapshot_service import _bank_context_from_note, _parse_bank_product_context


def test_explicit_bank_context_chooses_most_specific_catalog_match():
    assert _parse_bank_product_context("Расчетный счет застройщика") == ["BANK-DEVELOPER-ACCOUNT"]
    assert _parse_bank_product_context("Срочные депозиты") == ["BANK-TERM-DEPOSITS"]
    assert set(_parse_bank_product_context("Зарплатный проект ПСБ, расчётный счёт")) == {
        "BANK-PAYROLL", "BANK-CONTEXT-SETTLEMENT", "synthetic-settlement-account",
    }


def test_note_bank_context_respects_bank_attribution_clause_and_negation():
    assert _bank_context_from_note("РКО в Альфа-Банке, обсуждаем ПСБ.") == []
    assert _bank_context_from_note("ЗП в Сбербанке, ПСБ предложил условия.") == []
    assert _bank_context_from_note("ЗП в ПСБ, планируем расширение штата.") == ["BANK-PAYROLL"]
    assert _bank_context_from_note("Лизинг в ПСБ не нужен.") == []
    assert _bank_context_from_note("Переводят ЗП в ПСБ") == []
    assert set(_bank_context_from_note("ЗП и лизинг в ПСБ")) == {"BANK-PAYROLL", "BANK-LEASING"}
    assert _bank_context_from_note("Торговая компания на базовом РКО") == ["BANK-CONTEXT-SETTLEMENT"]
