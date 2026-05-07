import asyncio
import json
import pandas as pd
from typing import Dict, Any, List, Optional
from datetime import datetime

from app.utils.dispatcher import dispatcher
from app.services.llm import anthropic_client
from app.utils.logger import logger


class ValidatorAgent:
    """
    Validates query results against business rules using LLM.
    
    Responsibilities:
    - Normalize inconsistent legacy data (strings to numbers, date parsing)
    - Call LLM with explicit timeout to validate business rules
    - Handle LLM failures gracefully with documented fallback
    - Return structured validation errors
    """
    
    # Non-functional constraints
    LLM_TIMEOUT_SECONDS = 1.8  # p95 < 2s as per spec
    MAX_ROWS_FOR_VALIDATION = 100  # Limit to prevent LLM overload
    
    # Fallback strategy when LLM fails: "allow" | "block" | "partial"
    LLM_FAILURE_MODE = "partial"
    
    def __init__(self):
        self.llm_client = anthropic_client
    
    def _normalize_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Normalize legacy data inconsistencies.
        - Converts numeric strings to numbers
        - Handles date format variations
        Returns normalized DataFrame.
        """
        df_normalized = df.copy()
        
        for col in df_normalized.columns:
            try:
                # Try to convert numeric strings to numbers
                if df_normalized[col].dtype == "object":
                    numeric_attempt = pd.to_numeric(df_normalized[col], errors="coerce")
                    if numeric_attempt.notna().sum() > 0.5 * len(df_normalized):
                        df_normalized[col] = numeric_attempt
                        logger.debug(f"Converted column '{col}' to numeric")
                    else:
                        # Try date parsing
                        try:
                            date_attempt = pd.to_datetime(df_normalized[col], errors="coerce")
                            if date_attempt.notna().sum() > 0.5 * len(df_normalized):
                                df_normalized[col] = date_attempt
                                logger.debug(f"Converted column '{col}' to datetime")
                        except Exception:
                            pass
            except Exception as e:
                logger.warning(f"Normalization failed for column '{col}': {e}")
                continue
        
        return df_normalized
    
    def _sample_data_for_llm(self, df: pd.DataFrame) -> str:
        """
        Prepare data summary for LLM validation.
        Limits to MAX_ROWS_FOR_VALIDATION to keep prompt manageable.
        """
        sample_df = df.head(self.MAX_ROWS_FOR_VALIDATION)
        return sample_df.to_string(max_rows=10, max_colwidth=50)
    
    async def _call_llm_with_timeout(
        self, 
        system_prompt: str, 
        user_message: str
    ) -> Optional[str]:
        """
        Call LLM with explicit timeout.
        Returns None if timeout or error occurs.
        """
        try:
            task = asyncio.create_task(
                asyncio.to_thread(
                    self.llm_client.client.messages.create,
                    model=self.llm_client.default_model,
                    max_tokens=1024,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_message}],
                )
            )
            result = await asyncio.wait_for(task, timeout=self.LLM_TIMEOUT_SECONDS)
            return result.content[0].text
        except asyncio.TimeoutError:
            logger.warning(f"LLM validation timeout after {self.LLM_TIMEOUT_SECONDS}s")
            return None
        except Exception as e:
            logger.error(f"LLM validation error: {e}")
            return None
    
    async def validate(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        Validates dataset against business rules.
        
        Returns:
        {
            "valid": bool,
            "errors": [{"row": int, "field": str, "issue": str, "severity": "error|warning"}],
            "fallback_applied": bool,
            "fallback_reason": Optional[str]
        }
        """
        if df.empty:
            return {
                "valid": True,
                "errors": [],
                "fallback_applied": False,
                "fallback_reason": None
            }
        
        # Step 1: Normalize legacy data
        try:
            df_normalized = self._normalize_data(df)
            logger.info("Data normalization completed successfully")
        except Exception as e:
            logger.error(f"Data normalization failed: {e}")
            return {
                "valid": False,
                "errors": [{"row": -1, "field": "_global", "issue": f"Data normalization failed: {e}", "severity": "error"}],
                "fallback_applied": True,
                "fallback_reason": "normalization_error"
            }
        
        # Step 2: Call LLM for business rule validation
        data_summary = self._sample_data_for_llm(df_normalized)
        
        system_prompt = """Eres un experto en validación de datos de negocio. 
        Analiza el dataset provisto y identifica violaciones de reglas de negocio comunes:
        - Valores inconsistentes o imposibles (ej: fecha futura, valores negativos donde no permitido)
        - Datos incompletos o faltantes críticos
        - Relaciones entre campos que no tienen sentido
        
        Devuelve un JSON con estructura:
        {
            "valid": bool,
            "issues": [
                {"row_index": int, "field": str, "issue": str, "severity": "error|warning"}
            ]
        }
        Si el dataset es válido, devuelve {"valid": true, "issues": []}.
        SOLO devuelve JSON válido, sin markdown ni explicación adicional."""
        
        user_message = f"""Valida este dataset:
        
{data_summary}

Analiza si los datos cumplen reglas de negocio básicas."""
        
        llm_response = await self._call_llm_with_timeout(system_prompt, user_message)
        
        # Step 3: Handle LLM failure with fallback
        if llm_response is None:
            logger.warning(f"LLM validation failed, applying fallback mode: {self.LLM_FAILURE_MODE}")
            
            if self.LLM_FAILURE_MODE == "block":
                return {
                    "valid": False,
                    "errors": [{"row": -1, "field": "_global", "issue": "LLM validation timeout/error", "severity": "error"}],
                    "fallback_applied": True,
                    "fallback_reason": "llm_timeout_block"
                }
            elif self.LLM_FAILURE_MODE == "partial":
                return {
                    "valid": True,  # Allow but mark as unvalidated
                    "errors": [{"row": -1, "field": "_global", "issue": "Results not fully validated due to LLM timeout", "severity": "warning"}],
                    "fallback_applied": True,
                    "fallback_reason": "llm_timeout_partial"
                }
            else:  # "allow"
                return {
                    "valid": True,
                    "errors": [],
                    "fallback_applied": True,
                    "fallback_reason": "llm_timeout_allow"
                }
        
        # Step 4: Parse LLM response
        try:
            parsed = json.loads(llm_response)
            is_valid = parsed.get("valid", False)
            issues = parsed.get("issues", [])
            
            return {
                "valid": is_valid,
                "errors": issues,
                "fallback_applied": False,
                "fallback_reason": None
            }
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response: {e}")
            logger.debug(f"LLM response was: {llm_response}")
            
            # Fallback: treat parse error as validation warning
            return {
                "valid": True,
                "errors": [{"row": -1, "field": "_global", "issue": "Validation response unparseable", "severity": "warning"}],
                "fallback_applied": True,
                "fallback_reason": "llm_parse_error"
            }


# Singleton instance
validator_agent = ValidatorAgent()


@dispatcher.register_validator(name="business_rules_validator")
async def validate_business_rules(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Dispatcher hook for validator agent.
    Validates dataset against business rules.
    """
    return await validator_agent.validate(df)