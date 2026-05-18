# Karma mtlxstandard_surface -> OpenPBR MaterialX conversion (RECURSIVE)
# Select a Material Library node -> scans ALL subnets for Karma materials
# Converts each mtlxstandard_surface to mtlxopen_pbr_surface, reusing existing subnets or creating new ones.

import hou
import voptoolutils
import re

# ============================================================
# 1. Constant parameter mapping: Karma -> OpenPBR
# ============================================================
KARMA_TO_OPENPBR_MAP = {
    "base_color":           "base_color",
    "diffuse_roughness":    "base_roughness",
    "metalness":            "metalness",
    "specular_color":       "reflectivity_color",
    "specular_roughness":   "specular_roughness",
    "specular_IOR":         None,
    "specular_anisotropy":  None,
    "coat":                 None,
    "coat_color":           None,
    "coat_roughness":       None,
    "coat_IOR":             None,
    "sheen":                None,
    "sheen_color":          None,
    "sheen_roughness":      None,
    "subsurface":           None,
    "subsurface_color":     None,
    "subsurface_radius":    None,
    "emission":             "emission",
    "emission_color":       "emission_color",
    "opacity":              "opacity",
    "normal":               "geometry_normal",
    "transmission":         "transmission",
    "transmission_color":   "transmission_color",
}

# ============================================================
# 2. Network node mapping
# ============================================================
KARMA_TO_MTLX_NODE_MAP = {
    "mtlxtiledimage":    "mtlxtiledimage",
    "mtlxcolorcorrect":  "mtlxcolorcorrect",
    "mtlxbump":          "mtlxnormalmap",
    "mtlxbumpmap":       "mtlxnormalmap",
    "mtlxinvert":        "mtlxinvert",
    "mtlxnormalmap":     "mtlxnormalmap",
}

# ============================================================
# Helper: copy a parameter value
# ============================================================
def copy_parm(src_node, dst_node, src_name, dst_name):
    src_tuple = src_node.parmTuple(src_name)
    if src_tuple is not None:
        dst_tuple = dst_node.parmTuple(dst_name)
        if dst_tuple is not None:
            dst_tuple.set(src_tuple.eval())
        return
    src_parm = src_node.parm(src_name)
    if src_parm is not None:
        dst_parm = dst_node.parm(dst_name)
        if dst_parm is not None:
            dst_parm.set(src_parm.eval())

# ============================================================
# Recursive network replication (Karma texture network -> MTLX)
# ============================================================
def replicate_network(src_node, target_parent, replicated=None):
    if replicated is None:
        replicated = {}
    if src_node in replicated:
        return replicated[src_node]

    src_type = src_node.type().name()
    if src_type.startswith("mtlx::"):
        src_type = src_type[6:]
    if src_type.startswith("AV_"):
        src_type = src_type[3:]

    if src_type not in KARMA_TO_MTLX_NODE_MAP:
        print(f"    [SKIP] No MTLX mapping for node type: {src_type}")
        return None

    dest_type = KARMA_TO_MTLX_NODE_MAP[src_type]
    new_name = "MX_" + src_node.name()

    try:
        dest_node = target_parent.createNode(dest_type, node_name=new_name)
    except Exception as e:
        print(f"    [ERROR] Could not create {dest_type}: {e}")
        return None

    for parm in src_node.parms():
        try:
            if src_type == "mtlxtiledimage" and parm.name() == "file":
                val = parm.eval().replace("\t", "").strip()
                file_parm = dest_node.parm("file")
                if file_parm:
                    file_parm.set(val)
                continue
            dest_parm = dest_node.parm(parm.name())
            if dest_parm is not None:
                dest_parm.set(parm.eval())
        except Exception:
            pass

    replicated[src_node] = dest_node

    for i, inp in enumerate(src_node.inputs()):
        if inp is None:
            continue
        rep_inp = replicate_network(inp, target_parent, replicated)
        if rep_inp is not None:
            try:
                dest_node.setInput(i, rep_inp)
            except Exception as e:
                print(f"    [WARN] Could not set input {i}: {e}")

    return dest_node

# ============================================================
# Map Karma input name -> OpenPBR input name
# ============================================================
def karma_input_to_openpbr(input_name):
    if input_name in ("subsurface_color", "subsurface_radius", "subsurface_scale", "subsurface",
                       "specular_anisotropy", "specular_IOR", "coat", "coat_color", "coat_roughness",
                       "coat_IOR", "sheen", "sheen_color", "sheen_roughness"):
        return None
    direct = {
        "base_color":            "base_color",
        "diffuse_color":         "base_color",
        "diffuse_roughness":     "base_roughness",
        "texmap_diffuse":        "base_color",
        "texmap_roughness":      "base_roughness",
        "metalness":             "metalness",
        "specular_color":        "reflectivity_color",
        "specular_roughness":    "specular_roughness",
        "texmap_reflection":     "reflectivity_color",
        "texmap_reflectionGlossiness": "specular_roughness",
        "texmap_refraction":     "transmission_color",
        "normal":                "geometry_normal",
        "texmap_bump":           "geometry_normal",
        "bump":                  "geometry_normal",
        "emission":              "emission",
        "emission_color":        "emission_color",
        "texmap_self_illumination": "emission_color",
        "opacity":               None,
        "transmission":          "transmission",
        "transmission_color":    "transmission_color",
    }
    return direct.get(input_name)

# ============================================================
# Convert ONE Karma material -> OpenPBR (supports reusing existing subnet)
# ============================================================
def convert_karma_to_openpbr(karma_node, use_subnet=None):
    """
    Convert one mtlxstandard_surface to mtlxopen_pbr_surface.
    If use_subnet is provided (the Karma node's parent is already a subnet),
    reuse that subnet instead of creating a new one.
    """
    print(f"Converting: {karma_node.path()}")

    parent = karma_node.parent()
    orig_name = karma_node.name()

    # --- Get or create the subnet ---
    if use_subnet:
        # Karma node is already inside a subnet — reuse it
        subnet = use_subnet
        print(f"  Reusing existing subnet: {subnet.path()}")
    else:
        # Karma node is a direct child of the material library — create new subnet
        try:
            subnet = voptoolutils._setupMtlXBuilderSubnet(destination_node=parent)
        except Exception:
            try:
                subnet = voptoolutils.createNode(
                    "materialxbuilder",
                    node_name=f"OpenPBR_{orig_name}",
                    node_parent=parent
                )
            except Exception as e2:
                print(f"  [ERROR] Could not create MaterialX subnet: {e2}")
                return None
        subnet.setPosition(karma_node.position() + hou.Vector2(2, 0))

    # --- Find and remove the default mtlxstandard_surface from the subnet ---
    old_stdsurf = None
    for child in subnet.children():
        if child.type().name() == "mtlxstandard_surface":
            old_stdsurf = child
            break
    if old_stdsurf:
        old_stdsurf.destroy()

    # --- Create mtlxopen_pbr_surface ---
    new_stdsurf = subnet.createNode("mtlxopen_pbr_surface", node_name=orig_name)
    if not new_stdsurf:
        new_stdsurf = subnet.createNode("mtlxopenpbr_surface", node_name=orig_name)
    if not new_stdsurf:
        print(f"  [ERROR] Could not create mtlxopen_pbr_surface")
        return None

    new_stdsurf.setMaterialFlag(True)

    # Wire to subnet outputs
    out_mat = subnet.node("OUT_material")
    if out_mat:
        out_mat.setInput(0, new_stdsurf)
    out_surf = subnet.node("surface_output")
    if out_surf:
        out_surf.setInput(0, new_stdsurf)

    # --- Copy constant parameters ---
    for karma_parm, openpbr_parm in KARMA_TO_OPENPBR_MAP.items():
        if openpbr_parm is None:
            continue
        copy_parm(karma_node, new_stdsurf, karma_parm, openpbr_parm)

    # --- Replicate upstream texture network and wire ---
    processed_inputs = set()
    karma_inputs = karma_node.inputs()
    karma_input_names = karma_node.inputNames()

    for inp_idx, karma_inp in enumerate(karma_inputs):
        input_name = karma_input_names[inp_idx] if inp_idx < len(karma_input_names) else None
        if not karma_inp or not input_name:
            continue

        openpbr_input = karma_input_to_openpbr(input_name)
        if not openpbr_input:
            try:
                direct_idx = new_stdsurf.inputIndex(input_name)
                if direct_idx < 0:
                    print(f"  [SKIP] OpenPBR has no '{input_name}' input")
                    continue
                openpbr_input = input_name
            except Exception:
                continue

        processed_inputs.add(input_name)
        print(f"  Replicating: {input_name} -> {openpbr_input}")

        replicated = replicate_network(karma_inp, subnet)
        if not replicated:
            print(f"  [WARN] Failed to replicate: {input_name}")
            continue

        try:
            inp_idx = new_stdsurf.inputIndex(openpbr_input)
            new_stdsurf.setInput(inp_idx, replicated)
            print(f"  CONNECTED: {replicated.path()} -> {openpbr_input}")
        except Exception as e:
            print(f"  [ERROR] Could not connect {openpbr_input}: {e}")

    # Fallback: evalAsNode()
    for input_name in karma_input_names:
        if input_name in processed_inputs:
            continue
        openpbr_input = karma_input_to_openpbr(input_name)
        if not openpbr_input:
            continue
        try:
            inp_idx = new_stdsurf.inputIndex(openpbr_input)
            if inp_idx < 0:
                continue
        except Exception:
            continue
        try:
            parm = karma_node.parm(input_name)
            if not parm:
                continue
            connected_node = parm.evalAsNode()
            if not connected_node:
                continue
            replicated = replicate_network(connected_node, subnet)
            if not replicated:
                continue
            new_stdsurf.setInput(inp_idx, replicated)
            print(f"  CONNECTED (fallback): {replicated.path()} -> {openpbr_input}")
        except Exception as e:
            print(f"  [ERROR] Fallback connect failed: {e}")

    subnet.layoutChildren()

    # --- Rename: Karma gets _old, subnet gets original name ---
    karma_node.setName(orig_name + "_old", unique_name=False)

    if not use_subnet:
        subnet.setName(orig_name, unique_name=False)

    print(f"  DONE: {orig_name} (Karma -> OpenPBR)\n")
    return subnet

# ============================================================
# Fix material entries after conversion
# ============================================================
def fix_material_entries(matlib):
    num_entries = matlib.parm("materials").eval()
    for i in range(1, num_entries + 1):
        mat_vop_parm = matlib.parm(f"matnode{i}")
        mat_path_parm = matlib.parm(f"matpath{i}")
        if not (mat_vop_parm and mat_path_parm):
            continue
        vop_name = mat_vop_parm.eval()
        if vop_name.endswith("_old"):
            vop_name = vop_name[:-4]
        mat_path_parm.set("_" + vop_name)
        mat_vop_parm.set(vop_name)
        print(f"  Fixed entry {i}: matnode={vop_name}, matpath=_{vop_name}")
    matlib.layoutChildren()

# ============================================================
# Clean file paths (UNC -> Linux mount, .tx -> .rat)
# ============================================================
def collect_all_nodes(parent):
    result = []
    for child in parent.children():
        result.append(child)
        result.extend(collect_all_nodes(child))
    return result

def clean_file_paths(matlib):
    for node in collect_all_nodes(matlib):
        if node.type().name() == "mtlxtiledimage":
            file_parm = node.parm("file")
            if not file_parm:
                continue
            cur = file_parm.eval()
            new = cur
            if cur.startswith("//TMF_ONE/"):
                unc_match = re.match(r"^//TMF_ONE/([A-Z])/(.+)$", cur)
                if unc_match:
                    new = f"{unc_match.group(1)}:/{unc_match.group(2)}"
                else:
                    new = cur.replace("//TMF_ONE/", "G:/")
            if new.lower().endswith(".tx"):
                new = new[:-3] + ".rat"
            if new != cur:
                file_parm.set(new)
                print(f"  Path fixed: {node.path()}: {cur} -> {new}")

# ============================================================
# Set material path prefix
# ============================================================
def set_path_prefix(matlib):
    upstream = matlib.inputs()[0] if matlib.inputs() and matlib.inputs()[0] else None
    src_name = upstream.name() if upstream else matlib.name()
    prefix = f"/{src_name}/Materials/"
    p = matlib.parm("matpathprefix")
    if p:
        p.set(prefix)
        print(f"  Set matpathprefix = {prefix}")

# ============================================================
# MAIN — recursive scan
# ============================================================
def main():
    sel = hou.selectedNodes()
    if not sel:
        hou.ui.displayMessage("Please select a Material Library node.")
        return

    matlib = sel[0]
    if "materiallibrary" not in matlib.type().name().lower():
        hou.ui.displayMessage("Selected node is not a Material Library node.")
        return

    hou.setUpdateMode(hou.updateMode.Manual)

    try:
        # Recursive scan: find ALL mtlxstandard_surface nodes, including inside subnets
        all_karma = [
            n for n in collect_all_nodes(matlib)
            if n.type().name() == "mtlxstandard_surface"
        ]

        if not all_karma:
            hou.ui.displayMessage("No mtlxstandard_surface nodes found (scanned recursively).")
            return

        print(f"\n{'='*60}")
        print(f"Found {len(all_karma)} Karma material(s) (recursive scan)")
        print(f"Material Library: {matlib.path()}")
        print(f"{'='*60}\n")

        # Classify: direct children vs inside subnets
        direct_children = matlib.children()
        direct_paths = {n.path() for n in direct_children}

        converted = 0
        for karma in all_karma:
            # If the Karma node is inside a subnet, reuse that subnet
            parent = karma.parent()
            use_subnet = None
            if parent != matlib:
                # Check if parent is a subnet (not the matlib itself)
                if parent.type().name() in ("subnet", "materialxbuilder"):
                    use_subnet = parent
                    print(f"  Karma is inside subnet {parent.path()} — will reuse")

            result = convert_karma_to_openpbr(karma, use_subnet=use_subnet)
            if result:
                converted += 1

        # Post-processing
        print("Fixing material library entries...")
        fix_material_entries(matlib)

        print("Cleaning file paths...")
        clean_file_paths(matlib)

        print("Setting material path prefix...")
        set_path_prefix(matlib)

        # Delete old Karma materials recursively
        print("Deleting old Karma materials...")
        all_nodes = collect_all_nodes(matlib)
        for node in all_nodes:
            if node.name().endswith("_old"):
                node_path = node.path()
                node.destroy()
                print(f"  Deleted: {node_path}")

        print(f"\n{'='*60}")
        print(f"CONVERTED {converted}/{len(all_karma)} Karma material(s) to OpenPBR")
        print(f"{'='*60}")
    finally:
        hou.setUpdateMode(hou.updateMode.AutoUpdate)

if __name__ == "__main__":
    main()
