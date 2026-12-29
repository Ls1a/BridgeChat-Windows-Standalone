"""Offline check with installers from the two publishers. Never invokes or installs either tool."""
import sys, tempfile
from pathlib import Path
from unittest.mock import patch
project=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(project))
from cli_agents import CliAgents
import dependencies as d

if __name__=="__main__":
    assert len(sys.argv)==3 and not sys.flags.optimize
    tmp=project.parent/"tmp"
    tmp.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="CLI 目录-",dir=tmp) as demo:
        root=Path(demo)
        cli=CliAgents(root,root/"local",root/"roaming",root/"data",native=False)
        for actor,source in zip(("codex","wbcode"),sys.argv[1:]):
            spec=d._PACKAGES[actor]
            def use_archive(package,stream):
                with Path(source).open("rb") as archive:
                    while block:=archive.read(524288):
                        stream.write(block)
            with patch.object(d,"_download",use_archive):
                d.install(actor,cli.root)
            target=cli.root/"tools"/actor
            assert cli._resolve(actor)==[str(target/spec.entry)]
            assert d._x64(target/spec.entry)
            files=[p for p in target.rglob("*") if p.is_file()]
            print("PASS",spec.name,spec.algo,Path(source).stat().st_size,"archive bytes,",len(files),"files,",sum(p.stat().st_size for p in files),"staged bytes, x64 CLI found.")
