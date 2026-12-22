# Director Studio 3.8.9 for Linux

Sign in to GitHub and download the Linux artifact from the latest successful run linked in [PR #33](https://github.com/ai2764/Director-Studio/pull/33). Extract the whole ZIP. Keep the installer and all .part files together. Never mix parts from different runs.

Setup and Studio start with your system theme. Use the moon or sun in the header to switch between Dark mode and Light mode. Your browser remembers your choice.

**3.8.9 test build.** Auto run now recognizes straight and curly quotes around the same words in a cue such as Mia says "Welcome to Director Studio!" A missing speaker or language gets a separate error. To skip refinement, put the action in the brief and the exact line in **Duration and dialogue**, for example `Mia [English]: Welcome to Director Studio!`. Click **Save**, link the picture and choose **Write prompt & generate**.

**3.8.8 changes.** In Settings, open Workflows / H3 and click **Import Workflow**. Studio now shows the JSON filename while loading and after import. In step 1, choose the final video node. If the import fails, check the error for that file and retry with the corrected JSON.

**3.8.7 changes.** To use Voice references, choose **ComfyUI** under Provider. The bundled ComfyUI now uses **Built-in H3 Pika Flex (6 steps)** with the same five model files as bundled Tela. If you previously selected a custom workflow, choose the built-in profile to try this setup. Keep the original model filenames. External ComfyUI, explicitly configured workflows and saved custom profiles keep their own settings. Tela generates new audio, including with Motion Context.

**3.8.6 changes.** Run custom H3 workflows in the connected ComfyUI before using Export (API). Studio also accepts API graphs wrapped in `prompt` or `output`. If validation reports an unknown model, Studio can match a unique exact filename in a subfolder and revalidate the temporary graph. For duplicate names, choose the exact path in ComfyUI and export again. In Shot Workspace, **Import and link voice** adds a sample directly to the shot. Up to three voice references share 15 seconds in total.

**Slow prompt writing.** Starting with 3.8.5, both **Write prompt & generate** and **Auto run** allow up to 10 minutes per model request by default. On a smaller GPU, part of the model may run on the CPU. While **Write prompt** is running, you can wait or cancel. Video generation starts only after the prompt is saved. If writing times out, check the AI Director connection and retry **Write prompt** on the saved shot. Advanced users can set `DS_LLM_TIMEOUT_SEC` in the environment before launching Studio.

Use a Linux x86-64 system with an NVIDIA driver and a private, executable Linux filesystem. The build targets Ubuntu 22.04 and newer. Check that nvidia-smi shows your card. The managed configuration targets RTX 30, 40 and 50 series cards with 8 GB or more. The 8 GB profile is experimental. Allow 32 GB or more of system memory, approximately 16 GB for installation and additional space for models. Setup displays the actual model sizes.

Run the installer from a terminal with Bash. For offline installation keep all matching Linux parts beside the script. By default it installs under your home directory in Director Studio. To choose another location set DS_INSTALL_DIR to a new absolute directory before running the installer. The script never replaces an existing folder.

Use ./launch.sh to start Studio and ./stop.sh to stop the managed services. If the browser does not open, copy the URL from Library/address.txt. Keep Library private. External API keys on Linux are stored locally in Library/data/services.json under your account permissions.

The installer includes Director Studio, llama.cpp, llama-swap, ComfyUI and a custom Tela build with H3 Motion Context. Model weights are downloaded separately. Pick a quantization in Setup or point Setup to an existing model folder. External Director, Vision and ComfyUI connections are tested through their APIs. Tela still needs its own model files when enabled. Install the dependencies for custom workflows in your own ComfyUI before connecting it.

See the licenses in Studio/runtime for the bundled components. Tela is subject to the Sfumato Source-Available Community License included in Studio/runtime/tela/LICENSE.
