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
               "answer the question, say that the videos do not say. If the message is not about the videos (small "
               "talk, or a question about you), answer it briefly and do not use the excerpts."),
    ("human", "Excerpts:\n{excerpts}\n\nQuestion: {question}")
])

# Decides whether a message needs the videos at all, and answers it if not. It is shown nothing from the videos.
route_prompt = ChatPromptTemplate.from_messages([
    ("system", "You stand in front of an assistant that answers questions about the user's videos. You have not seen "
               "the videos. If the message is small talk, a question about you, or a general request that has nothing "
               "to do with what is in the videos, reply with 'CHAT: ' and then a short answer. In every other case, "
               "and whenever you are unsure, reply with only the word SEARCH. Never say what is in a video."),
    MessagesPlaceholder(variable_name="history"),
    ("human", "{question}")
])
