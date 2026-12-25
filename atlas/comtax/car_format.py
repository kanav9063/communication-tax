"""Keep the CAR scenario unchanged. State the return format for the driver only."""

PROMPT = "Return one JSON object in this format.\n"

DRIVER_FORMAT = (
    "\n\nOutput protocol for every turn, including the last. Previous turns are displayed as plain dialogue "
    "because the application extracts only user_message from your JSON. Return a single JSON object "
    "even if the previous reply looks like plain text. Include reasoning_if_continue_or_stop, "
    "user_message and conversation_control_keyword. Set the last field to CONTINUE, STOP or OUT_OF_SCOPE. "
    "Start your response with { and end it with }. No preamble or markdown."
)
