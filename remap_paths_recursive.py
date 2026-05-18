import hou

def collect_all_nodes(parent):
    """Recursively walk into every child, including inside subnets."""
    result = []
    for child in parent.children():
        result.append(child)
        result.extend(collect_all_nodes(child))
    return result

def remap_prefix_in_karma_tiled_images(matlib_node,
                                       src_prefix="//TMF_ONE/G/themissingframes4/",
                                       dst_prefix="/mnt/G/themissingframes4/"):
    if matlib_node is None:
        raise ValueError("matlib_node is None")

    if "materiallibrary" not in matlib_node.type().name().lower():
        raise ValueError(
            f"Not a Material Library: {matlib_node.path()} ({matlib_node.type().name()})"
        )

    src_n = src_prefix.rstrip("/") + "/"
    dst_n = dst_prefix.rstrip("/") + "/"

    all_nodes = collect_all_nodes(matlib_node)
    print(f"Scanning {len(all_nodes)} nodes under {matlib_node.path()}")

    scanned = 0
    changed = 0

    with hou.undos.group(f"Remap in mtlxtiledimage"):
        for n in all_nodes:
            if n.type().name() != "mtlxtiledimage":
                continue

            scanned += 1
            p = n.parm("file")
            if not p:
                continue

            cur = p.unexpandedString()
            if not cur:
                continue

            if cur.lower().startswith(src_n.lower()):
                rest = cur[len(src_n):]
                new_val = dst_n + rest

                if new_val != cur:
                    print(f"[CHANGE] {n.path()}")
                    print(f"    {cur}")
                    print(f" -> {new_val}")
                    p.set(new_val)
                    changed += 1

    print(f"\nDone. mtlxtiledimage scanned: {scanned}, paths changed: {changed}")


# --- Run on selected Material Library ---
sel = hou.selectedNodes()
if not sel:
    hou.ui.displayMessage("Please select a Material Library node.")
    raise Exception("No node selected.")

matlib = sel[0]
try:
    remap_prefix_in_karma_tiled_images(
        matlib,
        src_prefix="//TMF_ONE/G/themissingframes4/",
        dst_prefix="/mnt/G/themissingframes4/"
    )
except Exception as e:
    hou.ui.displayMessage(str(e))
    raise
