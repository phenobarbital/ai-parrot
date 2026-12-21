---
kind: inline
jira_key: null
fetched_at: 2026-12-21T16:06:49Z
summary_oneline: AI-Parrot-owned standalone authentication SDK with coexisting C1 BasicAuth and C2 OAuth2 device flow
---

Pues han cometido un error garrafal, y he tomado una decisión, vamos a mudar esa lógica para dentro de ai-parrot tal y como existe el /login y el /admin, vamos a mudar el proposal para acá, permitir a un HTML standalone la opción C1 (he guardado troc-auth-basic.js que era la versión antigua) y luego implementar C2, tanto en la propia UI de /login de ai-parrot como en el .js para el HTML standalone, revisa y lee codebase antes de lanzar un sdd-proposal

## User confirmation — 2026-12-21

si, la idea es un unico SDK con los metodos y que un usuario pueda meter en un html embebido

## Federated SSO scope confirmation — 2026-12-21

Perfecto, ampliar C2 para incorporar Microsoft ADFS y Microsoft Azure, la ultima parte ("la aceptación de esos tokens por AgentTalk desde un HTML local real") ya está confirmada en el html.
