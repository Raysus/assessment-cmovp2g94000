from typing import Dict, Any
from app.agents.query_agent import QueryAgent
from app.agents.validator import validator_agent
from app.utils.logger import logger
from app.utils.dispatcher import dispatcher


class Orchestrator:
    def __init__(self):
        self.query_agent = QueryAgent()
        self.validator_agent = validator_agent

    async def process_request(self, user_query: str) -> Dict[str, Any]:
        logger.info(f"Processing user query: {user_query}")
        
        # Step 1: Generate and execute SQL
        query_result = await self.query_agent.execute(user_query)
        
        if not query_result.get("success"):
            return {"error": "Failed to generate valid results"}

        dataset = query_result.get("data")
        
        # Step 2: Validate results against business rules
        validation_result = await self.validator_agent.validate(dataset)
        logger.info(f"Validation result: valid={validation_result['valid']}, "
                   f"errors={len(validation_result.get('errors', []))}, "
                   f"fallback_applied={validation_result.get('fallback_applied', False)}")
        
        # Step 3: Build response with validation metadata
        return {
            "status": "success",
            "data": dataset,
            "metadata": query_result.get("metadata"),
            "validation": {
                "valid": validation_result.get("valid"),
                "errors": validation_result.get("errors", []),
                "fallback_applied": validation_result.get("fallback_applied", False),
                "fallback_reason": validation_result.get("fallback_reason")
            }
        }