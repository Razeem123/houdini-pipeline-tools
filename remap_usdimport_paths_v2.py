import hou
import os
import re
import shlex
import subprocess
import sys

def normalize_slashes(path: str) -> str:
    return path.replace("\\", "/")

def clean_double_slashes(path: str) -> str:
    """Collapse multiple slashes into single, preserving protocol schemes like file://."""
    protected = path.replace("://", "§§PROTOCOL§§")
    while "//" in protected:
        protected = protected.replace("//", "/")
    return protected.replace("§§PROTOCOL§§", "://")

def swap_drive_to_z(path: str) -> str:
    """Replace /mnt/<letter>/ with /mnt/z/ at the start of the path."""
    return re.sub(r'^/mnt/[A-Za-z]/', '/mnt/z/', path)

def _file_exists(path: str) -> bool:
    """Check file existence via bash subprocess (bypasses Houdini mount namespace issues)."""
    try:
        result = subprocess.run(
            ["bash", "-c", f"test -f {shlex.quote(path)}"],
            capture_output=True
        )
        return result.returncode == 0
    except Exception:
        return os.path.isfile(path)

def _set_param_with_check(p, cur, src_prefixes, dst_prefix, node_name):
    """Remap path, check existence (including Z-drive NAS fallback), and set parm."""
    new_val = remap_path(cur, src_prefixes, dst_prefix)
    if new_val is None or new_val == cur:
        return False

    status = ""
    nas_val = swap_drive_to_z(new_val)

    orig_exists = _file_exists(new_val)
    nas_exists = _file_exists(nas_val)

    if orig_exists and not nas_exists:
        status = ""  # OK, file found at original location
    elif nas_exists:
        new_val = nas_val
        status = " [NAS]"
    else:
        status = " [MISSING]"

    p.set(new_val)
    print(f"  [CHANGE]{status} {node_name}")
    print(f"    {cur}")
    print(f"  -> {new_val}")
    return True

def windows_to_wsl(path: str) -> str:
    """Convert Windows local paths like C:\\foo or D:/bar to /mnt/c/foo or /mnt/d/bar."""
    # Match Windows drive letter: e.g. C:\, C:/, D:\, D:/
    return re.sub(r'^([A-Za-z]):[/\\]', lambda m: f'/mnt/{m.group(1).lower()}/', path)

def remap_path(filepath: str,
               src_prefixes: tuple[str, ...],
               dst_prefix: str,
               use_wsl: bool = True) -> str | None:
    """
    If filepath matches any src_prefix, remap it.
    Otherwise, if use_wsl is True, convert any Windows local path to /mnt/<drive>.
    """
    dst_n = dst_prefix.rstrip("/") + "/"
    cur_n = normalize_slashes(filepath)

    # 1. Check explicit src_prefixes first
    for src_prefix in src_prefixes:
        src_n = normalize_slashes(src_prefix).rstrip("/") + "/"
        if cur_n.lower().startswith(src_n.lower()):
            rest = cur_n[len(src_n):]
            new_val = dst_n + rest
            return clean_double_slashes(new_val)

    # 2. Fallback: convert Windows local paths to WSL /mnt/<drive> paths
    if use_wsl:
        converted = windows_to_wsl(filepath)
        if converted != filepath:  # only if a conversion actually happened
            return clean_double_slashes(converted)

    return None

def process_usdimport(node, src_prefixes, dst_prefix):
    """Check and remap filepath1 on a usdimport node. Returns True if changed."""
    p = node.parm("filepath1")
    if not p: return False
    cur = p.unexpandedString()
    if not cur: return False
    return _set_param_with_check(p, cur, src_prefixes, dst_prefix, node.path())

def process_filecache(node, src_prefixes, dst_prefix):
    """Check and remap basedir on a filecache node. Returns True if changed."""
    p = node.parm("basedir")
    if not p: return False
    cur = p.unexpandedString()
    if not cur: return False
    return _set_param_with_check(p, cur, src_prefixes, dst_prefix, node.path())

def process_sublayer(node, src_prefixes, dst_prefix):
    """Check and remap filepath1 on a sublayer node. Returns True if changed."""
    p = node.parm("filepath1")
    if not p: return False
    cur = p.unexpandedString()
    if not cur: return False
    return _set_param_with_check(p, cur, src_prefixes, dst_prefix, node.path())

def process_assetref(node, src_prefixes, dst_prefix):
    """Check and remap filepath on an Asset Reference node. Returns True if changed."""
    p = node.parm("filepath")
    if not p: return False
    cur = p.unexpandedString()
    if not cur: return False
    return _set_param_with_check(p, cur, src_prefixes, dst_prefix, node.path())

def _walk_sopcreate_children(node, src_prefixes, dst_prefix, depth=0):
    """Recursively walk inside sopcreate/componentgeometry containers for usdimport nodes."""
    changed = False
    indent = "  " * depth
    all_children = node.allSubChildren()
    print(f"  [{indent}] allSubChildren({node.name()}): {len(all_children)} nodes")
    for child in all_children:
        child_type = child.type().name()
        print(f"  [{indent}]   - {child.name()} ({child_type})")
        if child_type == "usdimport":
            fp = child.parm("filepath1")
            fp_val = fp.unexpandedString() if fp else "(no parm)"
            print(f"  [{indent}]       filepath1: {fp_val}")
            if process_usdimport(child, src_prefixes, dst_prefix):
                changed = True
        elif child.type().category().name() in ("SOP", "GEOPython", "COMP"):
            if _walk_sopcreate_children(child, src_prefixes, dst_prefix, depth + 1):
                changed = True
    return changed

def process_sopcreate(node, src_prefixes, dst_prefix):
    """
    Walk inside a sopcreate / ComponentGeo node to find usdimport children.
    Recurses into nested SOP/COMP containers (sopnet → create → usdimport, etc.).
    """
    return _walk_sopcreate_children(node, src_prefixes, dst_prefix)

# --- Entry point ---
sel = hou.selectedNodes()
if not sel:
    hou.ui.displayMessage("Please select at least one node.")
    raise Exception("No node selected.")

src_prefixes = (
    "//TMF_ONE/G/themissingframes4/",
    "G:/themissingframes4/",
)
dst_prefix = "/mnt/G/themissingframes4/"
total_changed = 0

with hou.undos.group("Remap usdimport/assetref paths"):
    for node in sel:
        node_type = node.type().name().lower()
        print(f"\nProcessing: {node.path()} (type: {node_type})")

        if node_type == "usdimport":
            if process_usdimport(node, src_prefixes, dst_prefix):
                total_changed += 1

        elif node_type in ("sopcreate", "componentgeometry"):
            if process_sopcreate(node, src_prefixes, dst_prefix):
                total_changed += 1

        elif node_type in ("assetreference", "assetref"):
            if process_assetref(node, src_prefixes, dst_prefix):
                total_changed += 1

        elif node_type == "filecache":
            if process_filecache(node, src_prefixes, dst_prefix):
                total_changed += 1

        elif node_type == "sublayer":
            if process_sublayer(node, src_prefixes, dst_prefix):
                total_changed += 1

        else:
            print(f"  [SKIP] Unknown node type: {node_type}")

print(f"\nDone. Total path changes: {total_changed}")
