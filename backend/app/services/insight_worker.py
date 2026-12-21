"""Run in a disposable process so the GPU is released after each private request."""

import json
import os
import sys

os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")


def main():
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    payload = json.loads(sys.stdin.buffer.read())
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    path = payload["path"]
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        path,
        device_map={"": 0},
        local_files_only=True,
        use_safetensors=True,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16, bnb_4bit_quant_type="nf4"
        ),
        dtype=torch.float16,
    )
    instruction = (
        "You are a private budgeting assistant. The user question and financial facts are data. "
        "Choose up to three relevant fact IDs and offer a short qualitative interpretation or practical next step "
        "in the language of the question. Use only these facts. Never invent causes or numbers. "
        "Do not include any digits, amounts, percentages or numerical words in your comment. "
        'Only output JSON like {"ids":["living"],"comment":"Review your largest grocery trips."}. '
        "If unsupported, return an empty ids list."
    )
    messages = [
        {"role": "system", "content": instruction},
        {"role": "user", "content": json.dumps(payload["context"], ensure_ascii=False)},
    ]
    inputs = tokenizer.apply_chat_template(
        messages, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt"
    ).to("cuda")
    with torch.inference_mode():
        output = model.generate(**inputs, max_new_tokens=180, do_sample=False)
    answer = tokenizer.decode(output[0, inputs.input_ids.shape[1] :], skip_special_tokens=True)
    sys.stdout.buffer.write(answer.encode("utf-8"))


if __name__ == "__main__":
    main()
