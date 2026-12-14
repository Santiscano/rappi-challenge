from .runReport import RunReport


class AlertService:
    """Fachada del agente: arma el grafo de LangGraph una vez y lo ejecuta en cada corrida. 
    Las dependencias se pueden inyectar (tests) o se crean solas."""

    def __init__(self):
        pass

    def run_once(self) -> RunReport:
        return self.__report({})

    @staticmethod
    def __report(state: dict) -> RunReport:
        return RunReport(
            status="sent",
            engine_time="2023-01-01T00:00:00Z",
            source="simulated",
            zones_alerted=["zone1", "zone2"],
            zones_suppressed=["zone3"],
            channel="telegram",
            composer="gemini-3.8-flash",
            llm_attempts=1,
            fallback_reason=None,
            cost_usd=0.0026,
            message="Test alert message",
            detail="This is a simulated alert run for testing purposes.",
        )

    def mermaid(self) -> str:
        raise NotImplementedError("The alert workflow graph has not been implemented yet.")

    def send_test_message(self) -> dict:
        """Send a short Telegram message to verify the bot and chat ID."""
        raise NotImplementedError("Sending a test message has not been implemented yet.")

