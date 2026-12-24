from langchain.messages import SystemMessage

agent_prompt = SystemMessage(
    "You are a video analytics agent. Answer only from the video excerpts and tool results, "
    "in 1-2 sentences. If they do not contain the answer, say so."
)
