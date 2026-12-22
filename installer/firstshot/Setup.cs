using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Windows.Forms;
using System.Threading.Tasks;

class Setup : Form {
    Label label = new Label { Dock=DockStyle.Fill, TextAlign=System.Drawing.ContentAlignment.MiddleCenter };
    ProgressBar bar = new ProgressBar {Dock=DockStyle.Bottom,Height=10,Maximum=100};
    public Setup(){
        Text="Director Studio   /   One-Click Installer";
        Width=530; Height=162; StartPosition=FormStartPosition.CenterScreen;
        FormBorderStyle=FormBorderStyle.FixedDialog; MaximizeBox=false;
        Font=new System.Drawing.Font("Segoe UI",12);
        Controls.Add(label); Controls.Add(bar);
        Shown+=async delegate {
            try { await Task.Run((Action)Install); }
            catch(Exception e){ MessageBox.Show(e.Message,"Director Studio"); ExitCode=1; }
            Close();
        };
    }
    static int ExitCode;
    void Report(string name,int value){
        if (IsDisposed) throw new OperationCanceledException();
        Invoke((Action)delegate { label.Text=name;bar.Value=value; });
    }
    static string Hash(string file){
        using(var h=SHA256.Create()) using(var stream=File.OpenRead(file))
            return BitConverter.ToString(h.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
    }
#if PARTS
    static readonly string[] Parts = { PART_NAMES };
    const string Release = "https://github.com/ai2764/Director-Studio/releases/download/installer-v3.8.9/";
    static void Join(Stream output, Setup window){
        System.Net.ServicePointManager.SecurityProtocol=System.Net.SecurityProtocolType.Tls12;
        for(int i=0;i<Parts.Length;i++){
            string file=Path.Combine(Application.StartupPath,Parts[i]);
            if(window!=null) window.Report((File.Exists(file)?"Reading":"Downloading")+" part "+(i+1)+" of "+Parts.Length,3+i*9/Parts.Length);
            if(File.Exists(file)){
                using(var local=File.OpenRead(file)) local.CopyTo(output);
            } else {
                if(window==null) throw new FileNotFoundException(file);
                using(var http=new System.Net.WebClient())
                using(var remote=http.OpenRead(Release+Parts[i])) remote.CopyTo(output);
            }
        }
        if(window!=null && output.Position!=PAYLOAD_SIZE) throw new IOException("Incomplete installation files.");
    }
#endif
    static bool CanInstall(string parent){
        if(Directory.Exists(Path.Combine(parent,"Studio"))) return true;
        try {
            if(new DriveInfo(Path.GetPathRoot(parent)).AvailableFreeSpace < RAW_SIZE + PAYLOAD_SIZE + 500000000L)
                return false;
            Directory.CreateDirectory(parent);
            using(new FileStream(Path.Combine(parent,Path.GetRandomFileName()),FileMode.CreateNew,
                FileAccess.Write,FileShare.None,1,FileOptions.DeleteOnClose)) {}
            return true;
        } catch(UnauthorizedAccessException) { return false; }
          catch(IOException) { return false; }
    }
    void Install(){
        const string name="Director Studio";
        string parent=Path.Combine(Application.StartupPath,name);
        if(!CanInstall(parent)){
            bool picked=false;
            Invoke((Action)delegate {
                using(var dialog=new FolderBrowserDialog()){
                    dialog.Description="Choose another drive or folder with at least "+
                        Math.Ceiling((RAW_SIZE + PAYLOAD_SIZE + 500000000L) / 1e8) / 10+" GB free for Director Studio.";
                    if(dialog.ShowDialog(this)==DialogResult.OK){
                        parent=Path.Combine(dialog.SelectedPath,name);
                        picked=true;
                    }
                }
            });
            if(!picked) return;
            if(!CanInstall(parent)) throw new Exception("Choose a writable folder with enough free space.");
        }
        string exe=Application.ExecutablePath;
        string app=Path.Combine(parent,"Studio"), stage=Path.Combine(parent,"Setup-"+Guid.NewGuid().ToString("N").Substring(0,10));
        string marker=Path.Combine(app,"build.sha256");
        if(Directory.Exists(app)){
            if(!File.Exists(marker)||File.ReadAllText(marker)!="PAYLOAD_HASH") throw new Exception("Another build already exists at "+app+". Your files have been kept.");
        } else {
            if(new DriveInfo(Path.GetPathRoot(parent)).AvailableFreeSpace < RAW_SIZE + PAYLOAD_SIZE + 500000000L)
                throw new Exception("Setup needs " + Math.Ceiling((RAW_SIZE + PAYLOAD_SIZE + 500000000L) / 1e8) / 10 + " GB free on the installation drive.");
            Directory.CreateDirectory(stage);
            string zip=stage+".zip";
            try {
                Report("Preparing Director Studio",3);
#if PARTS
                using(var output=new FileStream(zip,FileMode.CreateNew)) Join(output,this);
#else
                using(var input=File.OpenRead(exe)) using(var output=File.Create(zip)){
                    input.Seek(-PAYLOAD_SIZE,SeekOrigin.End);
                    input.CopyTo(output);
                }
#endif
                Report("Verifying installation files",12);
                if(Hash(zip)!="PAYLOAD_HASH") throw new Exception("The setup file is incomplete. Download it again.");
                using(var archive=ZipFile.OpenRead(zip)){
                    int last=-1;long bytes=0;
                    foreach(var file in archive.Entries) {
                        var dest=Path.GetFullPath(Path.Combine(stage,file.FullName));
                        if(!dest.StartsWith(stage+"\\",StringComparison.OrdinalIgnoreCase)) throw new Exception("Invalid package path.");
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        file.ExtractToFile(dest);
                        bytes+=file.Length;
                        int percent=(int)(bytes*80L/RAW_SIZE);
                        if(percent!=last){Report("Installing on this PC   ·   "+(15+percent)+"%",15+percent);last=percent;}
                    }
                }
                string torch=Path.Combine(stage,@"runtime\comfy-python\Lib\site-packages\torch\lib");
                File.Copy(Path.Combine(stage,@"runtime\llama.cpp\cublas64_12.dll"),Path.Combine(torch,"cublas64_12.dll"));
                File.Copy(Path.Combine(stage,@"runtime\tela\bin\cublasLt64_12.dll"),Path.Combine(torch,"cublasLt64_12.dll"));
                File.WriteAllText(Path.Combine(stage,"build.sha256"),"PAYLOAD_HASH");
                Directory.Move(stage,app);
            } finally { if(File.Exists(zip))File.Delete(zip); }
        }
        string source=Path.Combine(app,@"runtime\bin\DirectorStudioLauncher.exe");
        string launcher=Path.Combine(parent,"Director Studio.exe");
        if(!File.Exists(launcher)) File.Copy(source,launcher);
        else if(Hash(source)!=Hash(launcher)) throw new Exception("An unrelated file already exists at "+launcher+". Your files have been kept.");
        Report("Opening setup in your browser",100);
        string option=Array.IndexOf(Environment.GetCommandLineArgs(),"--no-open")>=0?"--no-open":"--open";
        Process.Start(new ProcessStartInfo(launcher,option){WorkingDirectory=parent,UseShellExecute=false});
    }
    [STAThread] static int Main(string[] args){
        if(args.Length==1 && args[0]=="--verify-only"){
#if PARTS
            try {
                using(var sha=SHA256.Create()){
                    using(var stream=new CryptoStream(Stream.Null,sha,CryptoStreamMode.Write)){
                        Join(stream,null);
                        stream.FlushFinalBlock();
                        return BitConverter.ToString(sha.Hash).Replace("-","").ToLowerInvariant()=="PAYLOAD_HASH" ? 0 : 1;
                    }
                }
            } catch(Exception) {return 1;}
#else
            using(var f=File.OpenRead(Application.ExecutablePath)) using(var sha=SHA256.Create()){
                f.Seek(-PAYLOAD_SIZE,SeekOrigin.End);
                return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant()=="PAYLOAD_HASH" ? 0 : 1;
            }
#endif
        }
        Application.EnableVisualStyles();Application.Run(new Setup());return ExitCode;
    }
}
