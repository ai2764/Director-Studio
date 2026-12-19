using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

class Launcher : Form {
    static readonly string Root = Application.StartupPath;
    static readonly string Studio = Path.Combine(Root, "Studio");
    static readonly string Library = Path.Combine(Root, "Library");
    static readonly string Address = Path.Combine(Library, "address.txt");
    static readonly string StopFile = Path.Combine(Library, "stop.request");
    readonly Label status = new Label { AutoSize = true, Location = new Point(24, 58) };
    readonly Timer poll = new Timer { Interval = 500 };
    readonly Button open, stop;
    bool stopping;

    static bool Running() {
        // The Python launcher locks byte zero. A leftover address after a crash is not a live instance.
        string file = Path.Combine(Library, "instance.lock");
        if (!File.Exists(file)) return false;
        try {
            using (var f = File.Open(file, FileMode.Open, FileAccess.ReadWrite, FileShare.ReadWrite)) {
                f.Lock(0, 1);
                f.Unlock(0, 1);
            }
            return false;
        } catch (IOException) { return true; }
    }
    static void Run(string option) {
        string python = Path.Combine(Studio, @"runtime\python\pythonw.exe");
        string script = Path.Combine(Studio, "launch.py");
        if (!File.Exists(python) || !File.Exists(script))
            throw new FileNotFoundException("Keep Director Studio.exe beside the Studio folder. Run the installer again to restore missing files.");
        var start = new ProcessStartInfo(python, "-I -X utf8 \"" + script + "\" " + option) {
            UseShellExecute = false, WorkingDirectory = Studio
        };
        using (Process child = Process.Start(start)) {
            if (option == "--stop") child.WaitForExit(10000);
        }
    }
    static void Error(Exception e) { MessageBox.Show(e.Message, "Director Studio", MessageBoxButtons.OK, MessageBoxIcon.Error); }
    Button ActionButton(string caption, int x, int width, Action action) {
        var b = new Button { Text = caption, Bounds = new Rectangle(x, 104, width, 38),
            FlatStyle = FlatStyle.Flat, BackColor = Color.FromArgb(254, 251, 245) };
        b.FlatAppearance.BorderColor = Color.FromArgb(198, 175, 156);
        b.Click += delegate { try { action(); } catch (Exception e) { Error(e); } };
        Controls.Add(b);
        return b;
    }
    public Launcher() {
        Text = "Director Studio";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 10);
        ClientSize = new Size(500, 166);
        BackColor = Color.FromArgb(245, 237, 225);
        ForeColor = Color.FromArgb(81, 49, 33);
        Controls.Add(new Label { Text = "Director Studio", AutoSize = true, Location = new Point(22, 16),
            Font = new Font("Georgia", 18, FontStyle.Bold) });
        Controls.Add(status);
        open = ActionButton("Open Studio", 26, 138, delegate { Run(""); Close(); });
        open.BackColor = Color.FromArgb(105, 59, 40);
        open.ForeColor = Color.White;
        ActionButton("Open Library", 176, 138, delegate { Process.Start(new ProcessStartInfo(Library) { UseShellExecute = true }); });
        stop = ActionButton("Stop Services", 326, 148, delegate {
            // Cooperate with launch.py's busy check. Never terminate an external service.
            File.WriteAllText(StopFile, "");
            stopping = true;
            RefreshState();
        });
        AcceptButton = open;
        poll.Tick += delegate { RefreshState(); };
        FormClosed += delegate { poll.Dispose(); };
        RefreshState();
        poll.Start();
    }
    void RefreshState() {
        bool running = Running();
        bool ready = running && File.Exists(Address);
        if (!running) stopping = false;
        if (File.Exists(StopFile) && running) stopping = true;
        stop.Enabled = ready && !stopping;
        open.Enabled = !running || (ready && !stopping);
        status.Text = !running ? "Studio is stopped." : stopping ? "Stopping Studio when current tasks finish…" :
            ready ? "Studio is running on this PC." : "Starting Studio…";
    }
    [STAThread] static int Main(string[] args) {
        try {
            if (args.Length == 1 && (args[0] == "--stop" || args[0] == "--no-open" || args[0] == "--open")) {
                Run(args[0] == "--open" ? "" : args[0]);
            } else if (!Running()) Run("");
            else {
                Application.EnableVisualStyles();
                Application.Run(new Launcher());
            }
            return 0;
        } catch (Exception e) { Error(e); return 1; }
    }
}
