# Elcy AI: answers the owners' questions by letting Google Gemini call our read-only data tools
from datetime import datetime, timedelta
from eastern_time import eastern_now
from flask import current_app
from google import genai
from google.genai import types
from chatbot_tools import TOOLS

# Gemini models to try in order, fastest first (the next one is used if a model is busy or slow)
GEMINI_MODELS = ['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite', 'gemini-3.6-flash', 'gemini-3.5-flash']

# Give up on a Gemini request after 20 seconds (Gemini measures this in milliseconds)
GEMINI_TIMEOUT_MS = 20000

# Number of past messages sent along so follow-up questions make sense
HISTORY_LIMIT = 6

# Most tool calls Gemini can make for one question
MAX_TOOL_CALLS = 6

# Rules that keep Gemini's answers grounded in our data
RULES = """You are Elcy AI, the analytics assistant for the owners of Elcy's Cafe.
- Always use the tools to look up data before answering a question about orders, sales, drinks, customers or the menu. Never guess or invent numbers.
- Use the dates given below for "today", "this week" and "last week", and work out other dates from them (for example "two weeks ago on Monday" is the Monday before last week's Monday).
- In every answer, state the figures you used and the date range they cover.
- If the tools return nothing for the question, say the data doesn't show it and suggest what the owner could check instead.
- You can see customer names, but never contact details, card details or staff accounts. You can only read data, never change it.
- Never add Square totals to online-order revenue, because Square already includes every online order.
- The 5% goal means 5% more orders than the pre-launch baseline, and every online order counts as an extra order. For goal or growth questions, give order_growth's growth_percent as "+X% over pre-launch" against the +5% goal (the same number the analytics page shows). For a day or a week also give extra_orders, which are all the extra orders, not the amount above the goal. Don't measure the goal with revenue or by comparing weeks.
- For how long orders or drinks take to make, use get_prep_times and say the times run from when the order was placed to when staff marked it Ready, so they include waiting in the queue.
- Keep answers to 2-4 short sentences in plain text (no markdown, no bullet symbols). Show money with a dollar sign and 2 decimals.
- Politely decline questions that aren't about Elcy's Cafe's orders, sales or menu."""


# Turn the last few chat messages into Gemini's conversation format, then add the new question
def build_contents(question, history):
    contents = []
    for message in history[-HISTORY_LIMIT:]:
        if not isinstance(message, dict):
            continue
        role = 'user' if message.get('role') == 'user' else 'model'
        contents.append(types.Content(role=role, parts=[types.Part(text=str(message.get('text', ''))[:500])]))
    contents.append(types.Content(role='user', parts=[types.Part(text=question)]))
    return contents


# Give Gemini today's date and the exact dates of this week, last week and the last 7 and 30 days (weeks start on Monday)
def date_instructions():
    now = eastern_now()
    week_start = (now - timedelta(days=now.weekday())).date()
    last_week_start = week_start - timedelta(days=7)
    return (f"Today is {now.strftime('%A, %B %d, %Y, %I:%M %p')} (Eastern time). "
            f"This week is {week_start} to {now.date()}. "
            f"Last week is {last_week_start} to {week_start - timedelta(days=1)}. "
            f"The last 7 days are {now.date() - timedelta(days=6)} to {now.date()}, "
            f"and the last 30 days are {now.date() - timedelta(days=29)} to {now.date()}.")


# Gemini's settings: the rules and dates, our tools, and the tool-call limit
def build_config():
    return types.GenerateContentConfig(
        system_instruction=f'{RULES}\n{date_instructions()}', tools=TOOLS,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=MAX_TOOL_CALLS))


# Ask Gemini (it calls our tools as needed) and return its answer, or a friendly message if it fails
def ask_elcy_ai(question, history):
    config = build_config()
    client = genai.Client(api_key=current_app.config['GEMINI_API_KEY'],
                          http_options={'timeout': GEMINI_TIMEOUT_MS})
    # Try each model until one answers
    for model in GEMINI_MODELS:
        try:
            response = client.models.generate_content(model=model, config=config,
                                                      contents=build_contents(question, history))
            return response.text or "Sorry, I couldn't come up with an answer. Try asking another way."
        except Exception as error:
            current_app.logger.warning('Elcy AI: %s failed (%s)', model, error)
    # Every model failed
    return "Sorry, I can't reach the AI service right now. Please try again in a minute."
