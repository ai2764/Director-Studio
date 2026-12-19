# Director Studio 3.8.4 for Linux

Sign in to GitHub and download the Linux artifact from the latest successful run linked in [PR #33](https://github.com/ai2764/Director-Studio/pull/33). Extract the whole ZIP. Keep the installer and all .part files together. Never mix parts from different runs.

Setup and Studio start with your system theme. Use the moon or sun in the header to switch between Dark mode and Light mode. Your browser remembers your choice.

Use a Linux x86-64 system with an NVIDIA driver and a private, executable Linux filesystem. The build targets Ubuntu 22.04 and newer. Check that nvidia-smi shows your card. The managed configuration targets RTX 30, 40 and 50 series cards with 8 GB or more. The 8 GB profile is experimental. Allow 32 GB or more of system memory, approximately 16 GB for installation and additional space for models. Setup displays the actual model sizes.

Run the installer from a terminal with Bash. For offline installation keep all matching Linux parts beside the script. By default it installs under your home directory in Director Studio. To choose another location set DS_INSTALL_DIR to a new absolute directory before running the installer. The script never replaces an existing folder.

Use ./launch.sh to start Studio and ./stop.sh to stop the managed services. If the browser does not open, copy the URL from Library/address.txt. Keep Library private. External API keys on Linux are stored locally in Library/data/services.json under your account permissions.

The installer includes Director Studio, llama.cpp, llama-swap, ComfyUI and a custom Tela build with H3 Motion Context. Model weights are downloaded separately. Pick a quantization in Setup or point Setup to an existing model folder. External Director, Vision and ComfyUI connections are tested through their APIs. Tela still needs its own model files when enabled. Install the dependencies for custom workflows in your own ComfyUI before connecting it.

See the licenses in Studio/runtime for the bundled components. Tela is subject to the Sfumato Source-Available Community License included in Studio/runtime/tela/LICENSE.
