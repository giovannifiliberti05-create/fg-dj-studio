using System; using System.Diagnostics; using System.IO; using System.Reflection; using System.Text; using System.Windows.Forms;
[assembly: AssemblyTitle("FG DJ STUDIO")]
[assembly: AssemblyProduct("FG DJ STUDIO")]
static class Avvio {
    [STAThread]
    static int Main() {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string app = Path.Combine(root, "app"), python = Path.Combine(root, "python", "python.exe");
        if (!File.Exists(python) || !File.Exists(Path.Combine(app, "main.py"))) {
            MessageBox.Show("Mancano dei file. Estrai tutto lo zip in una cartella e avvia FG DJ STUDIO da li'.", "FG DJ STUDIO", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
        var info = new ProcessStartInfo(python, "main.py") {
            WorkingDirectory = app, UseShellExecute = false, CreateNoWindow = true, RedirectStandardError = true
        };
        info.EnvironmentVariables["TORCH_HOME"] = Path.Combine(app, "modello");
        info.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
        var errors = new StringBuilder();
        try {
            using (var process = Process.Start(info)) {
                process.ErrorDataReceived += (s, e) => { if (e.Data != null) { if (errors.Length > 20000) errors.Remove(0, 10000); errors.AppendLine(e.Data); } };
                process.BeginErrorReadLine();
                process.WaitForExit();
                if (process.ExitCode == 0) return 0;
            }
        } catch (Exception error) { errors.AppendLine(error.Message); }
        string log = Path.Combine(root, "errore.txt");
        try { File.WriteAllText(log, errors.ToString()); } catch (Exception) { }
        MessageBox.Show("L'app si e' chiusa per un errore. I dettagli sono in errore.txt.", "FG DJ STUDIO", MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }
}
