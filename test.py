import os
from openai import OpenAI

client = OpenAI(
  api_key=os.getenv("QWENCLOUD_API_KEY"),
  base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
)

completion = client.chat.completions.create(
  model="qwen3.7-plus",
  messages=[
    {"role": "user", "content": "Hello!o."}
  ]
)

print(completion.choices[0].message.content)