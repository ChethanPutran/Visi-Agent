from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

# 1. Redefine the prompt to handle a list of messages (history)
chat_prompt = ChatPromptTemplate.from_messages([
    ("system", "You are a video analytics chat assistant. Answer user questions based on the video context."),
    MessagesPlaceholder(variable_name="history"), # This handles the 'messages' list
    ("human", "{question}")
])

# One question about several videos, answered in a single call
multi_video_prompt = ChatPromptTemplate.from_messages([
    ("system", "You answer questions about several videos, using only the excerpts given. Each excerpt starts with "
               "the name of its video and its time. Say which video each fact comes from. If the excerpts do not "
               "answer the question, say that the videos do not say."),
    ("human", "Excerpts:\n{excerpts}\n\nQuestion: {question}")
])
