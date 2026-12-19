using System;
using System.Text;
using System.Windows.Forms;

static class ChooseFolder {
    [STAThread]
    static void Main() {
        Application.EnableVisualStyles();
        using (var dialog = new FolderBrowserDialog()) {
            dialog.Description = "Choose the model folder containing diffusion_models, loras, text_encoders and vae.";
            dialog.ShowNewFolderButton = true;
            if (dialog.ShowDialog() == DialogResult.OK) {
                var bytes = Encoding.UTF8.GetBytes(dialog.SelectedPath);
                using (var output = Console.OpenStandardOutput())
                    output.Write(bytes, 0, bytes.Length);
            }
        }
    }
}
