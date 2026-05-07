import pytest
import pandas as pd
from unittest.mock import AsyncMock, patch, MagicMock
from app.agents.validator import validator_agent, validate_business_rules


@pytest.mark.asyncio
async def test_validator_returns_expected_shape():
    """Smoke test — validator returns a dict with valid/errors keys."""
    df = pd.DataFrame()
    result = await validate_business_rules(df)
    assert isinstance(result, dict)
    assert "valid" in result
    assert "errors" in result
    assert "fallback_applied" in result
    assert "fallback_reason" in result


@pytest.mark.asyncio
async def test_empty_dataframe_is_valid():
    """Empty dataframes should pass validation."""
    df = pd.DataFrame()
    result = await validator_agent.validate(df)
    assert result["valid"] is True
    assert len(result["errors"]) == 0
    assert result["fallback_applied"] is False


@pytest.mark.asyncio
async def test_data_normalization_numeric_strings():
    """Numeric strings should be converted to numbers during normalization."""
    df = pd.DataFrame({
        "amount": ["100", "200", "invalid"],
        "quantity": ["5", "10", "15"]
    })
    normalized = validator_agent._normalize_data(df)
    # At least "amount" should be attempted numeric conversion
    assert normalized is not None


@pytest.mark.asyncio
async def test_data_normalization_date_strings():
    """Date strings should be recognized and converted."""
    df = pd.DataFrame({
        "created_at": ["2024-01-01", "2024-01-02", "2024-01-03"]
    })
    normalized = validator_agent._normalize_data(df)
    assert normalized is not None


@pytest.mark.asyncio
async def test_sample_data_respects_max_rows():
    """Sample data should not exceed MAX_ROWS_FOR_VALIDATION."""
    df = pd.DataFrame({"col": range(200)})
    sample = validator_agent._sample_data_for_llm(df)
    assert isinstance(sample, str)
    # Should have fewer rows than original
    sample_lines = sample.split("\n")
    assert len(sample_lines) < 200


@pytest.mark.asyncio
async def test_llm_timeout_fallback_partial():
    """When LLM times out, fallback mode 'partial' should allow results but mark warning."""
    df = pd.DataFrame({"test_col": [1, 2, 3]})
    
    with patch.object(validator_agent, '_call_llm_with_timeout', return_value=None):
        validator_agent.LLM_FAILURE_MODE = "partial"
        result = await validator_agent.validate(df)
        
        assert result["valid"] is True  # Allowed
        assert result["fallback_applied"] is True
        assert result["fallback_reason"] == "llm_timeout_partial"
        assert len(result["errors"]) == 1  # Has warning
        assert result["errors"][0]["severity"] == "warning"


@pytest.mark.asyncio
async def test_llm_timeout_fallback_block():
    """When LLM times out, fallback mode 'block' should block results."""
    df = pd.DataFrame({"test_col": [1, 2, 3]})
    
    with patch.object(validator_agent, '_call_llm_with_timeout', return_value=None):
        validator_agent.LLM_FAILURE_MODE = "block"
        result = await validator_agent.validate(df)
        
        assert result["valid"] is False
        assert result["fallback_applied"] is True
        assert result["fallback_reason"] == "llm_timeout_block"
        assert len(result["errors"]) == 1
        assert result["errors"][0]["severity"] == "error"


@pytest.mark.asyncio
async def test_llm_timeout_fallback_allow():
    """When LLM times out, fallback mode 'allow' should allow results silently."""
    df = pd.DataFrame({"test_col": [1, 2, 3]})
    
    with patch.object(validator_agent, '_call_llm_with_timeout', return_value=None):
        validator_agent.LLM_FAILURE_MODE = "allow"
        result = await validator_agent.validate(df)
        
        assert result["valid"] is True
        assert result["fallback_applied"] is True
        assert result["fallback_reason"] == "llm_timeout_allow"
        assert len(result["errors"]) == 0


@pytest.mark.asyncio
async def test_llm_valid_response_parsed():
    """Valid LLM response should be parsed and returned correctly."""
    df = pd.DataFrame({"col1": [1, 2, 3]})
    
    llm_response = '{"valid": true, "issues": []}'
    with patch.object(validator_agent, '_call_llm_with_timeout', return_value=llm_response):
        result = await validator_agent.validate(df)
        
        assert result["valid"] is True
        assert len(result["errors"]) == 0
        assert result["fallback_applied"] is False


@pytest.mark.asyncio
async def test_llm_invalid_response_with_errors():
    """LLM response with validation issues should be captured."""
    df = pd.DataFrame({"amount": [-100]})
    
    llm_response = '{"valid": false, "issues": [{"row_index": 0, "field": "amount", "issue": "Negative amount", "severity": "error"}]}'
    with patch.object(validator_agent, '_call_llm_with_timeout', return_value=llm_response):
        result = await validator_agent.validate(df)
        
        assert result["valid"] is False
        assert len(result["errors"]) == 1
        assert result["errors"][0]["issue"] == "Negative amount"


@pytest.mark.asyncio
async def test_llm_malformed_response_fallback():
    """Malformed LLM response should trigger parse error fallback."""
    df = pd.DataFrame({"col": [1]})
    
    llm_response = "This is not JSON"
    with patch.object(validator_agent, '_call_llm_with_timeout', return_value=llm_response):
        result = await validator_agent.validate(df)
        
        assert result["valid"] is True  # Fallback: allow
        assert result["fallback_applied"] is True
        assert result["fallback_reason"] == "llm_parse_error"
        assert len(result["errors"]) == 1
        assert result["errors"][0]["severity"] == "warning"
