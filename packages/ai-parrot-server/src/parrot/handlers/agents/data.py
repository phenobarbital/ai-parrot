import uuid
from aiohttp import web
from navigator.views import BaseView
from navigator.responses import JSONResponse
from navigator_auth.decorators import is_authenticated

from parrot.bots.data import PandasAgent
from parrot.handlers.navigator_access import ToolGate, authorize_protected_action
from parrot.registry import agent_registry
from parrot.tools.manager import protected_dispatch, protected_turn_denied
from parrot.utils.paths import validate_path_segment


@is_authenticated()
class DataAnalystHandler(BaseView):
    """Create an ephemeral PandasAgent without replacing an existing registration."""

    async def post(self) -> web.Response:
        """Require configuration rights before constructing or registering the analyst."""
        request = self.request
        try:
            payload = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest(reason="Invalid analyst request") from exc
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(reason="Expected a JSON object")

        name = payload.get("name", "In-Memory Data Analyst")
        agent_name = payload.get("agent_name", name)
        agent_id = payload.get("agent_id") or str(uuid.uuid4())
        chatbot_id = payload.get("chatbot_id") or str(uuid.uuid4())
        if not all(isinstance(value, str) and value.strip() for value in (name, agent_name, agent_id, chatbot_id)):
            raise web.HTTPBadRequest(reason="Invalid analyst name or identifier")
        try:
            validate_path_segment(agent_id, name="agent_id")
            validate_path_segment(chatbot_id, name="chatbot_id")
        except ValueError as exc:
            raise web.HTTPBadRequest(reason="Invalid analyst identifier") from exc

        context = await authorize_protected_action(request, action="agent:configure", resource_name=name)
        # Client-chosen aliases must not extend a grant for one agent to another.
        aliases = [agent_name]
        if payload.get("agent_id"):
            aliases.append(agent_id)
        if payload.get("chatbot_id"):
            aliases.append(chatbot_id)
        for alias in sorted(set(aliases) - {name}):
            current = await authorize_protected_action(request, action="agent:configure", resource_name=alias)
            if (current.user_id, current.tenant_id) != (context.user_id, context.tenant_id):
                raise web.HTTPForbidden(reason="Access denied")

        manager = request.app.get("bot_manager")

        def check_available() -> None:
            """Check both registries before construction and again after asynchronous configuration."""
            if agent_registry.has(chatbot_id) or (manager is not None and chatbot_id in manager.get_bots()):
                raise web.HTTPConflict(reason="Analyst already registered")

        check_available()
        gate = ToolGate(request, context)
        with protected_dispatch(context, gate):
            agent = PandasAgent(
                name=name,
                agent_id=agent_id,
                chatbot_id=chatbot_id,
                agent_name=agent_name,
                use_llm=payload.get("use_llm", "google"),
                llm=payload.get("llm"),
                system_prompt=payload.get("system_prompt"),
                instructions=payload.get("instructions", "Analyze the provided datasets."),
                dataframes={},
            )
            await agent.configure(request.app)
            if gate.denial is not None:
                raise gate.denial
            if protected_turn_denied():
                raise web.HTTPForbidden(reason="Access denied")
            check_available()
            agent_registry.register_instance(name=chatbot_id, instance=agent, replace=False)
            if manager is not None:
                manager.add_agent(agent)

        return JSONResponse(
            {
                "status": "success",
                "message": "Empty PandasAgent created successfully",
                "chatbot_id": chatbot_id,
                "agent_id": agent_id,
                "agent_name": agent_name,
                "llm": payload.get("llm"),
                "use_llm": payload.get("use_llm", "google"),
            }
        )
