from anthropic import Anthropic

from app.config import settings

def call_vendor(prompt: str, context: list[str]) -> str:
    
    client = Anthropic(
        api_key=settings.anthropic_api_key,
        timeout=60.0,
    )
    
    full_prompt = [prompt.strip()]
                   
    if len(context) > 0:
        full_prompt.append('Here is relevant context:')
        for file in context:
            full_prompt.append(file.strip())   

    full_prompt = '\n'.join(full_prompt)
    
    message = client.messages.create(
        max_tokens=1000,
        messages=[
            {
                "role": "user",
                "content": full_prompt,
            }
        ],
        model="claude-haiku-4-5-20251001",
    )

    response = []
    for block in message.content:
        if block.type == "text":
            response.append(block.text)
    
    return '\n'.join(response)