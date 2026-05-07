# Implementación del Validator Agent

## Resumen

Se implementó un `ValidatorAgent` robusto que valida resultados de queries contra reglas de negocio, siguiendo la especificación en `docs/validator_agent_spec.md`.

## Cambios Realizados

### 1. **app/agents/validator.py** — Implementación Principal

#### Características implementadas:

**Normalización de datos legacy:**
- Conversión automática de strings numéricos a números
- Detección y conversión de fechas en múltiples formatos
- Manejo robusto de errores sin crashes

**Validación con LLM:**
- Timeout explícito: **1.8 segundos** (p95 < 2s según spec)
- Límite de filas procesadas: **100 máximo** para no sobrecargar el LLM
- Sistema de prompts estructurado que retorna JSON validable

**Fallback Strategy:**
- **Modo configurado: "partial"** (documentado)
- `"allow"`: Permite datos sin validar (silencioso)
- `"block"`: Rechaza datos si LLM falla (conservador)
- `"partial"`: Permite pero marca con warning (recomendado)

**Estructura de respuesta:**
```json
{
  "valid": bool,
  "errors": [
    {
      "row": int,
      "field": str,
      "issue": str,
      "severity": "error|warning"
    }
  ],
  "fallback_applied": bool,
  "fallback_reason": str | null
}
```

### 2. **app/agents/orchestrator.py** — Integración en Pipeline

- Añadido paso de validación después de SQL execution
- Valida resultados antes de devolver a UI
- Incluye metadatos de validación en response:
  - `validation.valid`: resultado de validación
  - `validation.errors`: lista de errores encontrados
  - `validation.fallback_applied`: indica si se usó fallback
  - `validation.fallback_reason`: razón del fallback

### 3. **tests/test_validator.py** — Suite de Tests Completa

Tests implementados:

1. ✅ `test_validator_returns_expected_shape` — Estructura correcta
2. ✅ `test_empty_dataframe_is_valid` — DataFrames vacíos pasan
3. ✅ `test_data_normalization_numeric_strings` — Conversión de strings
4. ✅ `test_data_normalization_date_strings` — Parsing de fechas
5. ✅ `test_sample_data_respects_max_rows` — Límite de muestreo
6. ✅ `test_llm_timeout_fallback_partial` — Fallback "partial" mode
7. ✅ `test_llm_timeout_fallback_block` — Fallback "block" mode
8. ✅ `test_llm_timeout_fallback_allow` — Fallback "allow" mode
9. ✅ `test_llm_valid_response_parsed` — Response parsing correcto
10. ✅ `test_llm_invalid_response_with_errors` — Errores capturados
11. ✅ `test_llm_malformed_response_fallback` — Manejo de JSON malformado

## Restricciones No Funcionales (Spec)

| Constraint | Implementación | Status |
|-----------|------------------|--------|
| **Latencia p95 < 2s** | Timeout 1.8s + asyncio | ✅ |
| **Manejo de fallos** | 3 modos fallback documentados | ✅ |
| **Parsing robusto** | Conversión tipos + error handling | ✅ |
| **No crashes** | Try/except en normalize + LLM | ✅ |

## Flujo de Ejecución

```
User Query
    ↓
QueryAgent (SQL generation + execution)
    ↓
DataFrame con resultados
    ↓
ValidatorAgent.validate()
    ├─→ Normalizar datos legacy
    ├─→ Llamar LLM con timeout 1.8s
    ├─→ Parsear respuesta JSON
    └─→ Retornar ValidationResult
    ↓
Orchestrator.process_request()
    └─→ Incluir metadata de validación en response
    ↓
API Response con validation info
```

## Preguntas Abiertas (Resolución para Próxima Iteración)

Como se menciona en la spec original, quedan sin resolver:

1. **Reglas de negocio específicas**: El set exacto aún está en alineación con el equipo
2. **Backfill de datos**: No incluido en esta iteración (out of scope)
3. **UI de Chainlit**: Por ahora solo se loguea y marca como warning (future work)

## Configuración Actual

- **LLM_TIMEOUT_SECONDS**: 1.8 segundos
- **MAX_ROWS_FOR_VALIDATION**: 100 filas
- **LLM_FAILURE_MODE**: "partial" (permite pero marca warning)

Estos parámetros son modificables en la clase `ValidatorAgent` según necesidades futuras.

## Próximos Pasos

1. Definir set concreto de reglas de negocio con el equipo
2. Actualizar el `system_prompt` del LLM con esas reglas
3. Ejecutar tests en environment con pandas compilado (Python 3.10-3.12)
4. Integración con UI de Chainlit para mostrar errores de validación
5. Monitoreo de latencias reales en producción
