"""Modelo compartilhado para as transcrições do Groq na Emily."""

MODELO = "whisper-large-v3"

# O Whisper recebe uma amostra do estilo esperado e da grafia dos termos.
# O restante da transcrição vem do áudio, inclusive gírias e autocorreções.
DICA_PTT = (
    "Ô, Emily, cê tá me ouvindo? Tô aqui, tá ligado? Mano, na moral, "
    "pera aí, véi. E aí, beleza? Zé ruela, paiosa, fechou, vambora. "
    "VS Code, Codex, GitHub, PowerShell, Python, Discord, OmniRoute, "
    "Hollow Knight, Palworld, Dying Light, radiância, Nightmare Grimm. "
    "Desktop, Downloads, Área de Trabalho, pasta, arquivo, terminal, log, pull request."
)
