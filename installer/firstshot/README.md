# Director Studio One-Click Installer for Windows

Sign in to GitHub and download the Windows artifact from the latest successful run linked in [PR #33](https://github.com/ai2764/Director-Studio/pull/33). Extract the whole ZIP. Keep the installer and all .part files together. Never mix parts from different runs.

Setup and Studio start with your system theme. Use the moon or sun in the header to switch between Dark mode and Light mode. Your browser remembers your choice.

**3.8.9 test build.** Auto run now recognizes straight and curly quotes around the same words in a cue such as Mia says "Welcome to Director Studio!" A missing speaker or language gets a separate error. To skip refinement, put the action in the brief and the exact line in **Duration and dialogue**, for example `Mia [English]: Welcome to Director Studio!`. Click **Save**, link the picture and choose **Write prompt & generate**.

**3.8.8 changes.** In Settings, open Workflows / H3 and click **Import Workflow**. Studio now shows the JSON filename while loading and after import. In step 1, choose the final video node. If the import fails, check the error for that file and retry with the corrected JSON.

**3.8.7 changes.** To use Voice references, choose **ComfyUI** under Provider. The bundled ComfyUI now uses **Built-in H3 Pika Flex (6 steps)** with the same five model files as bundled Tela. If you previously selected a custom workflow, choose the built-in profile to try this setup. Keep the original model filenames. External ComfyUI, explicitly configured workflows and saved custom profiles keep their own settings. Tela generates new audio, including with Motion Context.

**3.8.6 changes.** Run custom H3 workflows in the connected ComfyUI before using Export (API). Studio also accepts API graphs wrapped in `prompt` or `output`. If validation reports an unknown model, Studio can match a unique exact filename in a subfolder and revalidate the temporary graph. For duplicate names, choose the exact path in ComfyUI and export again. In Shot Workspace, **Import and link voice** adds a sample directly to the shot. Up to three voice references share 15 seconds in total.

**Slow prompt writing.** Starting with 3.8.5, both **Write prompt & generate** and **Auto run** allow up to 10 minutes per model request by default. On a smaller GPU, part of the model may run on the CPU. While **Write prompt** is running, you can wait or cancel. Video generation starts only after the prompt is saved. If writing times out, check the AI Director connection and retry **Write prompt** on the saved shot. Advanced users can set `DS_LLM_TIMEOUT_SEC` in the environment before launching Studio.

Save **DirectorStudio-Setup-3.8.9.exe** on the drive where you want to keep Studio. Double-click it to install into **Director Studio** beside the installer. If the folder is read-only or space is low, choose another location. Setup opens in your browser. No administrator access or cloud account is required. Setup creates no Start menu or desktop shortcuts.

## Start and stop Studio

Open the installation folder and double-click **Director Studio.exe**. Keep it beside the **Studio** and **Library** folders.

- When Studio is stopped, the app starts it and opens the setup page.
- When Studio is running, choose **Open Studio**, **Open Library** or **Stop Services**. Closing the browser leaves the services running.
- If the browser does not open, find the local address in **Library/address.txt**. After stopping, wait for **Studio is stopped** before reopening. Studio waits for active setup work to finish and leaves external services running.

The package includes Python, Director Studio, Node, motion-enabled Tela, ComfyUI 0.39 with its own Python and PyTorch runtime, ComfyUI client tools, FFmpeg, llama.cpp b11429 with CUDA and llama-swap v264.

Windows x64 installer. Setup detects GeForce RTX 30, 40 and 50 series GPUs (compute capability 8.6, 8.9 or 12.0). Each card needs at least 8 GB of dedicated VRAM and a compatible NVIDIA driver, version 570 or newer. Install a current driver for your card. Setup checks all NVIDIA devices, chooses the compatible card with the most free memory and uses that same device for AI Director and Tela. Restart Studio to repeat selection. VRAM on separate cards is never added together.

Close other GPU workloads before rendering. Tela waits for at least 6,800 MiB free. The 8 GB profile is experimental. An engine budget on a larger card does not guarantee the same outcome on a physical 8 GB board.

The 8 GB profile limits the video engine to 6 GiB and offloads 14 layers of Qwen3.8 27B to the GPU. The remaining layers run on the CPU. This trades speed for lower GPU usage. Plan for at least 32 GB of system RAM with other applications closed. We recommend 48 GB or more. These are planning estimates for the built-in two-picture sample, not verified hardware minimums. Larger scenes may require more memory. This installer uses INT8, a six-step Pika LoRA and native motion context.

## Choose a local AI Director quantization

Open **Custom setup → AI Director → Quantization** before downloading. The one-click path keeps Qwen3.8 27B Q4_K_M. On an 8 GB card, all four choices use CPU offload. The smaller versions reduce disk and memory use and may change prompt quality. External language services select their own models.

| Version | Director file | All seven local files |
| --- | ---: | ---: |
| Q4_K_M (default) | 19.0 GB | 73.1 GB |
| UD-IQ4_XS | 14.4 GB | 68.5 GB |
| Q3_K_M | 13.4 GB | 67.5 GB |
| Q2_K (experimental) | 10.8 GB | 64.9 GB |

Start with Q4_K_M for regular Director work. For less memory use, try UD-IQ4_XS first, then Q3_K_M. Q2_K is the smallest option. Review casting, dialogue and scene continuity carefully before rendering. File size alone does not predict response speed.

Only the selected GGUF is required. The vision projector is shared. Switching versions keeps your previous files and clears the previous setup result. Run checks again. Changing the model folder, GPU memory or download source preserves the selection.

Setup saves the selection in `Library/data/first-shot-options.json`. For manual setup, stop Studio and set the `quantization` field to one of the IDs above, keeping any other settings. The bundled `Studio/backend/app/first_run/director-quants.json` pins the default, filenames, byte counts, SHA-256 digests, download revisions and low-VRAM layer counts. The installer contains no GGUF files.

## Reuse existing models

Open **File names and paths** in setup. Keep the exact relative paths and file names under the selected model folder. Studio checks file sizes first and verifies SHA-256 when you run checks. External services manage their own models. Importing images requires no image-generation models. The full optional image-generation set takes about 53.45 GB after accounting for shared files.

## Run setup

Select Agree, download & check to prepare managed services. With the default Q4_K_M, full local setup uses 73.1 GB of weights plus working space. Allow 76 GB on the model drive. The EXE contains no weights. Copy any matching files under the relative paths in Custom setup or choose an existing model folder. Studio verifies managed files and keeps conflicting files intact. The default 27B GGUF and its vision projector use 19.6 GB together.

Setup checks a text reply, reads a generated two-color image, queues a 64px temporary ComfyUI preview, fetches its output, then checks Tela health and its model catalog when enabled. It does not generate a video. Select Open Director Studio, New, AI Assistant to start a project.

## Director Mode and asset workflows

Choose New, then Director, to plan and edit a storyboard with the AI Director. The local model can stay loaded between messages. Studio unloads it when a managed generation job needs the GPU.

The seven setup files cover the Director, Vision and Tela. Generating actors, scene angles and prop sheets in Assets requires additional Qwen Image models in ComfyUI. You can import existing images without these models. In Director Mode, open Assets and choose Generate Actors (53.2 GB) or Generate Scenes / Props (31.3 GB). Review the files and licenses, then choose Download. Shared files are reused. All three workflows together take about 53.45 GB. Keep 2 GB free for downloads. Pause and return to the same workflow to resume.

You can also copy matching files into the Studio model folder and choose Check again, then Verify files. Studio checks SHA-256 before opening the workflow. External ComfyUI skips these local checks and downloads. Manage those models on the server. GPU and RAM needs for these optional workflows may exceed the sample configuration.

- diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors (actors)
- diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors
- text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors
- vae/qwen_image_vae.safetensors
- loras/Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors (actors)
- loras/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors
- loras/qwen-image-edit-2511-multiple-angles-lora.safetensors (scenes and props)

## Existing services

Connect an OpenAI-compatible API with a model ID and optional key. It must support model discovery and Chat Completions. Use the same multimodal model for Vision or configure a separate Vision server. Keys are encrypted for your Windows account. Only use trusted servers. Selected services receive prompts and images. The test sends synthetic content only.

Connect a ComfyUI base URL to use its installed nodes and models. This skips bundled ComfyUI on restart. Leave Also prepare bundled Tela unchecked for ComfyUI-only video. With external Director, Vision and ComfyUI and Tela disabled, local weights are neither scanned nor downloaded. A server that shares this GPU can still occupy VRAM. Stop other GPU workloads before switching engines.

## Bundled Tela

This is a custom v0.4.27 build with a 22-frame Motion Context patch. No external Tela server is required. It cannot render until all five files below are available (53.5 GB). The H3 text encoder is independent of the Director LLM. The packaged engine exits after each job. External persistent servers in source and portable builds support DS_H3_TELA_AUTO_FREE.

- diffusion_models/Minimax-h3_Singularity_ref2va_Pruned_v1.3_int8.safetensors
- loras/pika_h3_flex_ref2va_v1_bf16.safetensors
- text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors
- vae/minimax_h3_audio_vae_fp32.safetensors
- vae/minimax_h3_video_vae_int8_convrot.safetensors

This is an unsigned, internal Windows test build. Do not redistribute until notices, corresponding source and all component terms are reviewed. Tela is based on sfumato-ai/tela v0.4.27 with a custom motion_context_frames patch for native 22-frame history conditioning, geometry checks, CLI and multipart parsing. See runtime/tela/LICENSE, licenses, and THIRD_PARTY_NOTICES.txt. The FFmpeg 8.0 full build from gyan.dev is GPL, see runtime/ffmpeg/LICENSE. The base staging notices include other optional components that are not installed here. Downloaded model licenses are separate.

- Auto adjusts the Tela budget up to 16 GiB. Choose Shared GPU to cap that budget at 12 GiB when sharing the card with another application. These are engine budgets, not total GPU usage limits.
- Hugging Face is the default. HF Mirror is an optional third-party source. Both use the same pinned revisions and SHA-256 hashes. Switch back to Hugging Face if the mirror is unavailable.
- Expand a file to open the exact version or copy its relative path. For manual setup, place the file under the chosen model root and select Verify local files. Found indicates a size match. Verified indicates a successful integrity check.
- Select a single download or prepare the full set without starting a render. Pause and resume downloads in the browser. Partial downloads remain in the selected folder. Move conflicting files out of the way before retrying.
- Pika H3 Flex at strength 1.0 is required by this six-step preset. The built-in Tela preset does not load arbitrary style LoRAs.

## Custom H3 in Full Studio

Studio starts the bundled ComfyUI on a free local port. Select Open ComfyUI in the setup header when ready, or open the URL recorded in Library/comfy-address.txt. Logs are in Library/comfy.log. Stop Services shuts down the bundled service. Finish ComfyUI jobs before stopping. Studio loads the model folder chosen at startup. After changing it, stop and reopen Studio to apply it to ComfyUI. Add any model weights, custom nodes and LoRAs required by your workflow. For an existing service, set DS_COMFY_BASE_URL in the environment or installed backend/.env and restart Studio. This disables automatic startup of the bundled service.

In Settings, open Workflows / H3 and import the API-format JSON exported by ComfyUI. Choose the final video, confirm the H3 input mapping, select Validate with ComfyUI, run the 56-frame test and select Use Workflow. In Production, choose Local · ComfyUI. Tela continues to use the built-in preset. To continue motion in a custom graph, connect and map its supported context input.

## Rebuild locally

Run npm ci and npm run build in frontend and harness, then npm prune --omit=dev in harness. Use Python 3.12+ on Windows with .NET Framework 4.8. Pass a previously staged Director Studio Python/Node runtime including runtime/ComfyUI, runtime/comfy-python, runtime/comfy-tools, both comfy command wrappers in runtime/bin, runtime/llama.cpp and runtime/llama-swap from installer PR #33 (--base), an FFmpeg distribution with bin/ffmpeg.exe, bin/ffprobe.exe, libx264 and LICENSE (--ffmpeg), and a verified patched Windows Tela v0.4.27 build with MANIFEST.json (--tela), the CUDA 12.8.1 toolkit bin directory (--cuda-bin) to build.py. Supply --output with an empty build directory. The generated setup includes the runtime, not the model files.

Build the patched Tela sources with CUDA 12.8.1 and CMake Release, using "-DCMAKE_CUDA_ARCHITECTURES=86;89;120" and target h3-cli. Stage the resulting bin/tela.exe with a matching manifest and update BINARY in backend/app/first_run/runtime.py after checking the output of cuobjdump --list-elf. Check all three native targets. The pinned llama.cpp CUDA backend includes native Ampere and Ada kernels and PTX for Blackwell. It uses CUDA 12.8 libraries from both runtime/llama.cpp and runtime/tela/bin through the launcher's private PATH.
