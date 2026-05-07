# Arquitectura: Validator Agent Integration

## Diagrama de Componentes

```
┌─────────────────────────────────────────────────────────────────┐
│                        API Endpoint                              │
│                    (FastAPI + Orchestrator)                      │
└───────────────────────┬─────────────────────────────────────────┘
                        │ user_query
                        ↓
┌─────────────────────────────────────────────────────────────────┐
│                   Orchestrator                                   │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │ 1. QueryAgent.execute(user_query)                        │  │
│  │    → Genera SQL + ejecuta                                │  │
│  │    → Retorna DataFrame con resultados                    │  │
│  └────────────┬─────────────────────────────────────────────┘  │
│               │                                                   │
│  ┌────────────↓─────────────────────────────────────────────┐  │
│  │ 2. ValidatorAgent.validate(df)                           │  │
│  │    → NUEVO: Valida contra reglas de negocio              │  │
│  │    → Retorna ValidationResult con errores                │  │
│  └────────────┬─────────────────────────────────────────────┘  │
│               │                                                   │
│  ┌────────────↓─────────────────────────────────────────────┐  │
│  │ 3. build_response(data, validation_metadata)             │  │
│  │    → Combina resultados + validación                     │  │
│  └────────────┬─────────────────────────────────────────────┘  │
└───────────────┼─────────────────────────────────────────────────┘
                │ {data, validation_metadata}
                ↓
           User Response
```

## ValidatorAgent Workflow Detallado

```
ValidatorAgent.validate(df: DataFrame)
│
├─ [if df.empty] → return {valid: true, errors: [], fallback_applied: false}
│
├─→ STEP 1: Data Normalization
│   │
│   ├─ For each column:
│   │  ├─ Try: pd.to_numeric() con errors='coerce'
│   │  │  └─ If >50% values converted → asignar como numeric
│   │  │
│   │  └─ Try: pd.to_datetime() con errors='coerce'
│   │     └─ If >50% values parsed → asignar como datetime
│   │
│   └─→ df_normalized = resultado
│
├─→ STEP 2: Prepare LLM Input
│   ├─ Sample primeras 100 filas (MAX_ROWS_FOR_VALIDATION)
│   ├─ Convertir a string con máximo 50 caracteres por celda
│   └─→ data_summary = string representation
│
├─→ STEP 3: LLM Validation con Timeout
│   │
│   ├─ system_prompt = instrucciones para validar reglas de negocio
│   ├─ user_message = dataset + instrucciones
│   │
│   ├─ Call: _call_llm_with_timeout()
│   │  ├─ Crea asyncio.Task
│   │  ├─ asyncio.wait_for(task, timeout=1.8s)
│   │  └─→ Retorna respuesta o None (si timeout/error)
│   │
│   └─ if response is None:
│       └─→ Goto STEP 4b (LLM Failure Fallback)
│
├─→ STEP 4a: Success Path - Parse LLM Response
│   ├─ json.loads(response)
│   ├─ Extract: valid (bool), issues (list)
│   └─→ return {valid, errors: issues, fallback_applied: false}
│
├─→ STEP 4b: Failure Path - Fallback Strategy
│   │
│   └─ if LLM_FAILURE_MODE == "block":
│       └─→ return {valid: false, errors: [LLM timeout], fallback_applied: true}
│       
│   └─ elif LLM_FAILURE_MODE == "partial":
│       └─→ return {valid: true, errors: [warning: not fully validated], fallback_applied: true}
│       
│   └─ elif LLM_FAILURE_MODE == "allow":
│       └─→ return {valid: true, errors: [], fallback_applied: true}
│
└─→ End
```

## Data Flow: Ejemplo Concreto

**Input DataFrame:**
```
     amount    date          status
0    "100"     "2024-01-01"  "active"
1    "200"     "2024-01-02"  "inactive"
2    "-50"     "invalid"     "active"
```

**After Normalization:**
```
     amount    date           status
0    100.0     2024-01-01     "active"
1    200.0     2024-01-02     "inactive"
2    -50.0     NaT            "active"
```

**LLM Prompt:**
```
Eres un experto en validación de datos de negocio. 
Analiza el dataset provisto y identifica violaciones de reglas de negocio comunes:
- Valores inconsistentes o imposibles (ej: fecha futura, valores negativos donde no permitido)
- Datos incompletos o faltantes críticos
- Relaciones entre campos que no tienen sentido

[... dataset ...]

Devuelve un JSON con estructura:
{
    "valid": bool,
    "issues": [
        {"row_index": int, "field": str, "issue": str, "severity": "error|warning"}
    ]
}
```

**LLM Response:**
```json
{
  "valid": false,
  "issues": [
    {
      "row_index": 2,
      "field": "amount",
      "issue": "Negative amount not allowed in transaction",
      "severity": "error"
    },
    {
      "row_index": 2,
      "field": "date",
      "issue": "Invalid date format",
      "severity": "warning"
    }
  ]
}
```

**Final Response to User:**
```json
{
  "status": "success",
  "data": [...DataFrame...],
  "metadata": {"source": "stub"},
  "validation": {
    "valid": false,
    "errors": [
      {
        "row_index": 2,
        "field": "amount",
        "issue": "Negative amount not allowed in transaction",
        "severity": "error"
      },
      {
        "row_index": 2,
        "field": "date",
        "issue": "Invalid date format",
        "severity": "warning"
      }
    ],
    "fallback_applied": false,
    "fallback_reason": null
  }
}
```

## Error Handling Scenarios

### Scenario 1: LLM Timeout (1.8s exceeded)

```
asyncio.wait_for() → asyncio.TimeoutError
├─ logger.warning("LLM validation timeout after 1.8s")
├─ LLM_FAILURE_MODE = "partial"
└─ return {
    valid: true,
    errors: [{severity: "warning", issue: "Results not fully validated due to LLM timeout"}],
    fallback_applied: true,
    fallback_reason: "llm_timeout_partial"
  }
```

### Scenario 2: LLM API Error (network, auth, etc.)

```
Exception in anthropic_client.messages.create()
├─ logger.error("LLM validation error: {e}")
└─ return fallback response (como Scenario 1)
```

### Scenario 3: Malformed JSON Response

```
json.JSONDecodeError
├─ logger.error("Failed to parse LLM response")
├─ logger.debug("LLM response was: {llm_response}")
└─ return {
    valid: true,
    errors: [{severity: "warning", issue: "Validation response unparseable"}],
    fallback_applied: true,
    fallback_reason: "llm_parse_error"
  }
```

### Scenario 4: Data Normalization Error

```
Exception in _normalize_data()
├─ logger.error("Data normalization failed: {e}")
└─ return {
    valid: false,
    errors: [{severity: "error", issue: "Data normalization failed: {e}"}],
    fallback_applied: true,
    fallback_reason: "normalization_error"
  }
```

## Integration with Dispatcher Pattern

El `dispatcher` existente permite ejecutar múltiples validadores:

```python
# Registrar validador
@dispatcher.register_validator(name="business_rules_validator")
async def validate_business_rules(df: pd.DataFrame) -> Dict[str, Any]:
    return await validator_agent.validate(df)

# Ejecutar todos los validadores registrados
validation_results = await dispatcher.run_validators(df)
# Retorna: [
#   {
#     "validator": "business_rules_validator",
#     "passed": true|false,
#     "errors": [...]
#   },
#   ... (más validadores)
# ]
```

Esto permite agregar validadores adicionales en el futuro sin modificar el orchestrator.

## Non-Functional Constraints Checklist

- ✅ **Latencia**: Timeout 1.8s + asyncio concurrent processing
- ✅ **Manejo de fallos**: 3 modos configurables + logging
- ✅ **Data parsing**: Normalization robusta con try/except
- ✅ **No crashes**: Error handling en todos los pasos críticos
- ✅ **Logging**: Nivel debug/info/warning/error para auditoría

## Configuración Recomendada para Producción

En `.env` o configuración:

```bash
# Timeout para LLM validation (segundos)
VALIDATOR_LLM_TIMEOUT=1.8

# Máximo de filas a pasar al LLM
VALIDATOR_MAX_ROWS=100

# Estrategia fallback: "allow", "block", "partial"
VALIDATOR_FAILURE_MODE=partial

# Modelo LLM a usar
ANTHROPIC_MODEL=claude-3-5-sonnet-20240620
```

Actualizar en `ValidatorAgent.__init__()` para usar estas variables de entorno.
