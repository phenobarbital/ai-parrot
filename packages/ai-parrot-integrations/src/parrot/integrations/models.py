"""
Shared configuration models for Bot Integrations.
"""
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Any, Union
from .telegram.models import TelegramAgentConfig
from .msteams.models import MSTeamsAgentConfig
from .whatsapp.models import WhatsAppAgentConfig
from .slack.models import SlackAgentConfig
try:
    from .msagentsdk.models import MSAgentSDKConfig
except ImportError:
    MSAgentSDKConfig = None  # type: ignore[assignment,misc]
try:
    from .msagentsdk.models import MSAgentIntegrationConfig
except ImportError:
    MSAgentIntegrationConfig = None  # type: ignore[assignment,misc]
try:
    from .a2a.models import A2AAgentConfig
except ImportError:
    A2AAgentConfig = None  # type: ignore[assignment,misc]


@dataclass
class IntegrationBotConfig:
    """
    Root configuration for all Bot Integrations.
    Supersedes TelegramBotsConfig.

    Loaded from {ENV_DIR}/integrations_bots.yaml.

    Example YAML structure:
        agents:
          MyTelegramBot:
            kind: telegram
            chatbot_id: hr_agent
            bot_token: "xxx"
          MyTeamsBot:
            kind: msteams
            chatbot_id: sales_agent
            client_id: "xxx"
            client_secret: "yyy"
    """
    agents: Dict[str, Union[TelegramAgentConfig, MSTeamsAgentConfig, WhatsAppAgentConfig, SlackAgentConfig, MSAgentSDKConfig, MSAgentIntegrationConfig, A2AAgentConfig]] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'IntegrationBotConfig':
        """Create config from dictionary (YAML parsed data)."""
        agents = {}
        if not data:
            return cls(agents=agents)

        agents_data = data.get('agents') or {}
        for name, agent_data in agents_data.items():
            if not agent_data:
                continue
            kind = agent_data.get('kind', 'telegram')
            if kind == 'telegram':
                agents[name] = TelegramAgentConfig.from_dict(name, agent_data)
            elif kind == 'msteams':
                agents[name] = MSTeamsAgentConfig.from_dict(name, agent_data)
            elif kind == 'whatsapp':
                agents[name] = WhatsAppAgentConfig.from_dict(name, agent_data)
            elif kind == 'slack':
                agents[name] = SlackAgentConfig.from_dict(name, agent_data)
            elif kind == 'msagentsdk':
                agents[name] = MSAgentSDKConfig.from_dict(name, agent_data)
            elif kind == 'a2a' and A2AAgentConfig is not None:
                try:
                    agents[name] = A2AAgentConfig.from_dict(name, agent_data)
                except ValueError as exc:
                    # One bad A2A entry must not stop the other integrations.
                    logging.getLogger(__name__).error("Skipping A2A integration: %s", exc)
            elif kind == 'msagent' and MSAgentIntegrationConfig is not None:
                agents[name] = MSAgentIntegrationConfig.from_dict(name, agent_data)
        return cls(agents=agents)

    def validate(self) -> List[str]:
        """
        Validate configuration and return list of errors.
        """
        errors = []
        for name, agent_config in self.agents.items():
            if not agent_config.chatbot_id:
                errors.append(f"Agent '{name}': missing 'chatbot_id'")
            
            if isinstance(agent_config, TelegramAgentConfig):
                if not agent_config.bot_token:
                    errors.append(
                        f"Agent '{name}': missing bot_token"
                    )
            elif isinstance(agent_config, MSTeamsAgentConfig):
                if not agent_config.client_id or not agent_config.client_secret:
                    errors.append(
                        f"Agent '{name}': missing client_id/client_secret"
                    )
            elif isinstance(agent_config, WhatsAppAgentConfig):
                if not agent_config.phone_id:
                    errors.append(
                        f"Agent '{name}': missing phone_id"
                    )
                if not agent_config.token:
                    errors.append(
                        f"Agent '{name}': missing token"
                    )
                if not agent_config.verify_token:
                    errors.append(
                        f"Agent '{name}': missing verify_token"
                    )
            elif isinstance(agent_config, SlackAgentConfig):
                if not agent_config.bot_token:
                    errors.append(
                        f"Agent '{name}': missing bot_token"
                    )
            elif isinstance(agent_config, MSAgentSDKConfig):
                if not agent_config.anonymous_auth:
                    if not agent_config.client_id:
                        errors.append(
                            f"Agent '{name}': missing client_id (required when anonymous_auth is false)"
                        )
                    if not agent_config.client_secret:
                        errors.append(
                            f"Agent '{name}': missing client_secret (required when anonymous_auth is false)"
                        )
        return errors
