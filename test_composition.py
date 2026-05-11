"""
Tests for composition_service.py

These tests use pytest with a real or mock DB session.
Run: pytest tests/ -v
"""
import pytest
from unittest.mock import MagicMock, patch
from app.services.composition_service import _extract_salt_name, classify_query_type
from app.nlp.query_router import classify_query


class TestExtractSaltName:
    def test_strips_dosage(self):
        assert _extract_salt_name("Paracetamol (500mg)") == "Paracetamol"

    def test_strips_numeric_dose(self):
        assert _extract_salt_name("Amoxycillin  (500mg) ") == "Amoxycillin"

    def test_strips_ml_dose(self):
        assert _extract_salt_name("Ambroxol (30mg/5ml)") == "Ambroxol"

    def test_empty_string(self):
        assert _extract_salt_name("") == ""

    def test_no_dosage(self):
        result = _extract_salt_name("Metformin")
        assert "Metformin" in result


class TestQueryRouter:
    def test_medicine_name(self):
        assert classify_query("Dolo 650") == "medicine_name"
        assert classify_query("Crocin") == "medicine_name"
        assert classify_query("Augmentin") == "medicine_name"

    def test_salt_detection(self):
        assert classify_query("Paracetamol 500mg") == "salt"
        assert classify_query("Amoxycillin 250mg") == "salt"

    def test_symptom_detection(self):
        assert classify_query("I have fever and headache") == "symptom"
        assert classify_query("cold and cough") == "symptom"
        assert classify_query("body pain") == "symptom"

    def test_short_query_defaults_to_name(self):
        # Short non-symptom queries → medicine_name
        result = classify_query("Dolo")
        assert result == "medicine_name"
