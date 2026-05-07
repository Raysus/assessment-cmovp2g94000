# Guía de Uso: Validator Agent

## Resumen Ejecutivo

Se implementó un `ValidatorAgent` robusto que:

✅ Normaliza datos legacy inconsistentes (strings → números, múltiples formatos de fecha)
✅ Valida resultados contra reglas de negocio usando LLM con timeout explícito (1.8s)
✅ Maneja fallos de LLM con fallback strategy configurables (allow/block/partial)
✅ Retorna errores estructurados con severidad y trazabilidad
✅ Se integra automáticamente en el pipeline Orchestrator → QueryAgent → ValidatorAgent

---

## 1. Uso Básico

### En el Orchestrator (automático)

```python
# El orchestrator ya incluye validación automáticamente
orchestrator = Orchestrator()
response = await orchestrator.process_request("What is the revenue by region?")

# Response incluye ahora:
{
    "status": "success",
    "data": pd.DataFrame(...),
    "metadata": {...},
    "validation": {
        "valid": true|false,
        "errors": [...],
        "fallback_applied": false,
        "fallback_reason": null
    }
}
```

### Uso Manual del ValidatorAgent

```python
from app.agents.validator import validator_agent
import pandas as pd

# Crear datos de prueba
df = pd.DataFrame({
    "amount": ["100", "200", "-50"],
    "date": ["2024-01-01", "2024-01-02", "invalid"],
    "status": ["active", "inactive", "active"]
})

# Validar
result = await validator_agent.validate(df)

# Resultado
print(result)
# {
#     "valid": false,
#     "errors": [
#         {"row": 2, "field": "amount", "issue": "Negative amount", "severity": "error"},
#         {"row": 2, "field": "date", "issue": "Invalid date", "severity": "warning"}
#     ],
#     "fallback_applied": false,
#     "fallback_reason": null
# }
```

---

## 2. Configuración

### Parámetros Configurables

En `app/agents/validator.py`, clase `ValidatorAgent`:

```python
class ValidatorAgent:
    # Timeout para LLM en segundos
    LLM_TIMEOUT_SECONDS = 1.8
    
    # Máximo de filas a pasar al LLM
    MAX_ROWS_FOR_VALIDATION = 100
    
    # Estrategia fallback: "allow" | "block" | "partial"
    LLM_FAILURE_MODE = "partial"
```

### Cambiar Modo Fallback

```python
# Modo 1: "allow" — Silencioso, permite datos sin validar
validator_agent.LLM_FAILURE_MODE = "allow"

# Modo 2: "block" — Conservador, rechaza si falla LLM
validator_agent.LLM_FAILURE_MODE = "block"

# Modo 3: "partial" — Balanceado, permite pero marca warning [RECOMENDADO]
validator_agent.LLM_FAILURE_MODE = "partial"
```

---

## 3. Entender los Resultados

### Estructura de Respuesta

```json
{
  "valid": bool,
  "errors": [
    {
      "row": int,              // -1 para errores globales
      "field": str,            // "_global" para errores no específicos
      "issue": str,            // Descripción del problema
      "severity": "error|warning"
    }
  ],
  "fallback_applied": bool,    // True si LLM falló y se usó fallback
  "fallback_reason": str|null  // "llm_timeout_partial", etc.
}
```

### Interpretación

```python
result = await validator_agent.validate(df)

if result["valid"]:
    if result["fallback_applied"]:
        print(f"⚠️  Parcialmente validado: {result['fallback_reason']}")
    else:
        print("✅ Validado exitosamente")
else:
    print("❌ Validación fallida:")
    for error in result["errors"]:
        print(f"  - Fila {error['row']}, Campo '{error['field']}': {error['issue']}")
```

---

## 4. Ciclos de Prueba

### Ejecutar Tests

```bash
# Instalar dependencias (si pandas compila correctamente)
pip install -r requirements.txt

# Ejecutar tests
python -m pytest tests/test_validator.py -v

# Tests específico
python -m pytest tests/test_validator.py::test_empty_dataframe_is_valid -v
```

### Tests Incluidos

- ✅ Validación de estructura de respuesta
- ✅ DataFrames vacíos
- ✅ Normalización de strings numéricos
- ✅ Parsing de fechas
- ✅ Respeto de límite de filas
- ✅ Todos los modos fallback (allow/block/partial)
- ✅ Parsing correcto de respuestas LLM
- ✅ Captura de errores LLM
- ✅ Manejo de JSON malformado

---

## 5. Logging

El ValidatorAgent registra eventos en diferentes niveles:

```python
# DEBUG: Conversiones de tipos exitosas
logger.debug("Converted column 'amount' to numeric")
logger.debug("LLM response was: {response}")

# INFO: Operaciones normales
logger.info("Data normalization completed successfully")
logger.info("Validation result: valid=true, errors=0, fallback_applied=false")

# WARNING: Fallos no críticos
logger.warning("Normalization failed for column 'x': {e}")
logger.warning("LLM validation timeout after 1.8s")

# ERROR: Fallos críticos
logger.error("Data normalization failed: {e}")
logger.error("Failed to parse LLM response: {e}")
logger.error("LLM validation error: {e}")
```

Para ver logs en desarrollo:

```bash
# Terminal con logging DEBUG
export LOG_LEVEL=DEBUG
python -m uvicorn app.main:app --reload --log-level debug
```

---

## 6. Casos de Uso

### Use Case 1: Validar datos de ventas

```python
df = pd.DataFrame({
    "invoice_id": ["INV-001", "INV-002", "INV-003"],
    "amount": ["1000.50", "-500", "2000"],
    "date": ["2024-01-01", "2024-01-02", "2024-13-40"],
    "status": ["paid", "pending", "cancelled"]
})

result = await validator_agent.validate(df)
# Detectaría: amount negativo (fila 1), fecha inválida (fila 2)
```

### Use Case 2: Validar datos con inconsistencias de tipo

```python
df = pd.DataFrame({
    "product_id": ["P001", "P002", "P003"],
    "quantity": [100, "50", 75],  # Mezcla int y string
    "price": ["9.99", "15.50", 12]  # Mezcla string y float
})

# _normalize_data() lo arreglará antes de pasar al LLM
result = await validator_agent.validate(df)
```

### Use Case 3: Fallback ante timeout de LLM

```python
# Simulando LLM que tarda más de 1.8s
# ValidatorAgent automáticamente:

if LLM_FAILURE_MODE == "allow":
    # Retorna: valid=true, errors=[], fallback_applied=true
    # ✅ Usuario ve resultados, con nota de auditoría
    
elif LLM_FAILURE_MODE == "block":
    # Retorna: valid=false, errors=[{issue: "LLM timeout"}]
    # ❌ Usuario no ve resultados, con motivo claro
    
elif LLM_FAILURE_MODE == "partial":  # Recomendado
    # Retorna: valid=true, errors=[{warning: "not fully validated"}]
    # ⚠️  Usuario ve resultados pero con aviso
```

---

## 7. Extensión Futura

### Agregar Reglas de Negocio Específicas

Actualizar el `system_prompt` en `ValidatorAgent.validate()`:

```python
system_prompt = """Eres un experto en validación de datos de negocio.
Analiza el dataset provisto y valida contra estas reglas:

1. REGLA_1: Ningún monto puede ser negativo
2. REGLA_2: La fecha debe estar en rango [2024-01-01, hoy]
3. REGLA_3: Status debe ser uno de: active, inactive, pending
4. REGLA_4: Revenue > 0 si status es 'active'

...
"""
```

### Integrar Más Validadores

El `dispatcher` permite agregar validadores adicionales:

```python
@dispatcher.register_validator(name="data_quality_validator")
async def validate_data_quality(df: pd.DataFrame):
    # Validación de duplicados, nulls, etc.
    return {"valid": ..., "errors": ...}

# Se ejecutarán juntos
results = await dispatcher.run_validators(df)
```

### Conectar con UI Chainlit

Próximo paso (future work):

```python
# En Chainlit callback
validation_result = await validator_agent.validate(df)

if not validation_result["valid"]:
    # Mostrar tabla de errores en Chainlit
    error_df = pd.DataFrame(validation_result["errors"])
    await cl.run_sync(display_error_table(error_df))
```

---

## 8. Troubleshooting

### Problema: Tests no corren (pandas build error)

**Solución**: Use Python 3.10-3.12 en lugar de 3.14
```bash
# Crear venv con Python 3.10
python3.10 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Problema: LLM timeout frecuente

**Diagnóstico**:
```python
# Aumentar timeout
validator_agent.LLM_TIMEOUT_SECONDS = 2.5

# O reducir datos
validator_agent.MAX_ROWS_FOR_VALIDATION = 50
```

### Problema: Muchos errores de validación falsos

**Solución**: Refinar `system_prompt` con contexto de dominio específico
```python
# Agregar contexto en system_prompt
system_prompt += "\nContexto: Datos de transacciones bancarias de 2024..."
```

### Problema: JSON malformado del LLM

**Verifica**:
```python
# Ver respuesta sin procesar
logger.debug(f"Raw LLM response: {llm_response}")

# Ajustar modelo si es necesario
self.llm_client.default_model = "claude-3-5-sonnet-20240620"
```

---

## 9. Monitoreo en Producción

### Métricas a Trackear

```python
# En tu observabilidad
metrics = {
    "validator.validation_duration_ms": duration,
    "validator.llm_timeout": fallback_applied and fallback_reason == "llm_timeout_*",
    "validator.errors_found": len(errors),
    "validator.fallback_mode": LLM_FAILURE_MODE
}
```

### Alertas Recomendadas

- ⚠️ Si `fallback_applied` > 5% de requests
- ⚠️ Si `validation_duration` > 2s
- 🔴 Si `valid=false` > 20% de requests (posible cambio en datos)

---

## 10. Preguntas Abiertas (Para Alineación con Equipo)

Como se menciona en la spec, quedan por definir:

1. **Conjunto exacto de reglas de negocio** para esta iteración
   - Valores permitidos por campo
   - Restricciones de rango
   - Relaciones entre campos

2. **Backfill de datos históricos** (out of scope actual)
   - ¿Ejecutar validador retrospectivamente?

3. **Integración con UI Chainlit** (future work)
   - ¿Mostrar errores directamente en chat?
   - ¿Formato de presentación?

---

## Resumen de Archivos Modificados

| Archivo | Cambio | Status |
|---------|--------|--------|
| `app/agents/validator.py` | Implementación completa ValidatorAgent | ✅ |
| `app/agents/orchestrator.py` | Integración validador en pipeline | ✅ |
| `tests/test_validator.py` | 11 tests cobertura completa | ✅ |
| `IMPLEMENTATION_SUMMARY.md` | Documentación implementación | ✅ |
| `ARCHITECTURE.md` | Diagramas y workflows detallados | ✅ |
| `USAGE_GUIDE.md` (este archivo) | Guía de uso y examples | ✅ |

---

**Próximo paso**: Definir con el equipo el set exacto de reglas de negocio y actualizar el `system_prompt` del LLM. ✅
