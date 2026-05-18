# Arnold map -> Karma MTLX map (crawl, swap, replay)
# 1) Crawl: for every Arnold node, record inputConnections() and outputConnections()
# 2) Swap: rename Arnold, create Karma
# 3) Replay: rewire from recorded connections

import hou

NODE_MAP = {
    "arnold::mtlximage": "mtlxtiledimage",
    "arnold::mtlxcolor_correct": "mtlxcolorcorrect",
    "arnold::mtlxnormal_map": "mtlxnormalmap",
    "arnold::mtlxbump2d": "mtlxnormalmap",
}

# Arnold parm name -> Karma parm name
PARAM_MAP = {
    "mtlxtiledimage": {
        "filename": "file",
        "color_space": "color_space",
    },
    "mtlxcolorcorrect": {
        "gamma": "gamma",
        "gain": "gain",
        "offset": "offset",
    },
    "mtlxinvert": {},
    "mtlxnormalmap": {
        "intensity": "scale",
    },
}


def crawl(parent):
    nodes = []
    stack = list(parent.children())

    while stack:
        n = stack.pop()
        nodes.append(n)

        try:
            stack.extend(n.children())
        except Exception:
            pass

    return nodes


def get_parm_value(node, parm_name):
    p = node.parm(parm_name)
    if p is not None:
        return p.eval()

    t = node.parmTuple(parm_name)
    if t is not None:
        return t.eval()

    return None


def set_parm_value(node, parm_name, value):
    p = node.parm(parm_name)
    if p is not None:
        p.set(value)
        return True

    t = node.parmTuple(parm_name)
    if t is not None:
        t.set(value)
        return True

    return False


def safe_name(item):
    try:
        return item.path()
    except Exception:
        try:
            return item.name()
        except Exception:
            return str(item)


def safe_set_input(dst_item, dst_input_idx, src_item, src_output_idx=0,
                   dst_input_name=None, src_output_name=None):
    """
    Prefer index-based wiring because it works for most nodes and dots.
    If that fails and we have named ports, try setNamedInput().
    """

    if dst_item is None or src_item is None:
        raise RuntimeError("Missing source or destination item")

    try:
        dst_item.setInput(dst_input_idx, src_item, src_output_idx)
        return True
    except Exception as index_error:
        if dst_input_name and hasattr(dst_item, "setNamedInput"):
            try:
                output_ref = src_output_name if src_output_name else src_output_idx
                dst_item.setNamedInput(dst_input_name, src_item, output_ref)
                return True
            except Exception as name_error:
                raise RuntimeError(
                    "index wiring failed: {} | named wiring failed: {}".format(
                        index_error, name_error
                    )
                )

        raise index_error


def main():
    sel = hou.selectedNodes()

    if not sel:
        hou.ui.displayMessage("Select a Material Library node.")
        return

    matlib = sel[0]

    hou.setUpdateMode(hou.updateMode.Manual)

    if "materiallibrary" not in matlib.type().name().lower():
        hou.ui.displayMessage("Not a Material Library.")
        return

    # ================================================================
    # STEP 1: Crawl every node, record Arnold connections
    # ================================================================
    all_nodes = crawl(matlib)
    arnold_nodes = [n for n in all_nodes if n.type().name() in NODE_MAP]
    arnold_set = set(arnold_nodes)

    if not arnold_nodes:
        hou.ui.displayMessage("No Arnold map nodes found.")
        return

    print("Found {} Arnold nodes\n".format(len(arnold_nodes)))

    arnold_inputs = {}
    arnold_outputs = {}

    for a in arnold_nodes:
        inputs = []

        for conn in a.inputConnections():
            # IMPORTANT:
            # inputNode/inputItem = upstream/source side
            # outputNode/outputItem = downstream/destination side

            src_node = conn.inputNode()
            src_item = conn.inputItem()
            src_out_idx = conn.outputIndex()
            a_in_idx = conn.inputIndex()

            try:
                src_out_name = conn.inputName()
            except Exception:
                src_out_name = None

            try:
                a_in_name = conn.outputName()
            except Exception:
                a_in_name = None

            inputs.append({
                "src_node": src_node,
                "src_item": src_item,
                "src_out_idx": src_out_idx,
                "src_out_name": src_out_name,
                "dst_in_idx": a_in_idx,
                "dst_in_name": a_in_name,
            })

        arnold_inputs[a] = inputs

        outputs = []

        for conn in a.outputConnections():
            dst_node = conn.outputNode()
            dst_item = conn.outputItem()
            a_out_idx = conn.outputIndex()
            dst_in_idx = conn.inputIndex()

            try:
                a_out_name = conn.inputName()
            except Exception:
                a_out_name = None

            try:
                dst_in_name = conn.outputName()
            except Exception:
                dst_in_name = None

            outputs.append({
                "dst_node": dst_node,
                "dst_item": dst_item,
                "src_out_idx": a_out_idx,
                "src_out_name": a_out_name,
                "dst_in_idx": dst_in_idx,
                "dst_in_name": dst_in_name,
            })

        arnold_outputs[a] = outputs

    total_in = sum(len(v) for v in arnold_inputs.values())
    total_out = sum(len(v) for v in arnold_outputs.values())

    print("Crawled: {} input connections, {} output connections\n".format(
        total_in, total_out
    ))

    # ================================================================
    # STEP 2: Swap Arnold nodes to Karma MTLX nodes
    # ================================================================
    node_map = {}
    old_nodes = []

    for a in arnold_nodes:
        src_type = a.type().name()
        dst_type = NODE_MAP[src_type]
        parent = a.parent()
        old_name = a.name()
        pos = a.position()

        saved = {}

        for arnold_parm, karma_parm in PARAM_MAP.get(dst_type, {}).items():
            value = get_parm_value(a, arnold_parm)
            if value is not None:
                saved[karma_parm] = value

        try:
            a.setName(old_name + "_old", unique_name=True)
        except Exception as e:
            print("  [ERR] Could not rename {}: {}".format(a.path(), e))
            continue

        try:
            new = parent.createNode(dst_type, node_name=old_name)
        except Exception as e:
            print("  [ERR] Could not create {} for {}: {}".format(
                dst_type, old_name, e
            ))

            try:
                a.setName(old_name, unique_name=True)
            except Exception:
                pass

            continue

        new.setPosition(pos)

        try:
            new.setColor(a.color())
        except Exception:
            pass

        for karma_parm, value in saved.items():
            try:
                set_parm_value(new, karma_parm, value)
            except Exception as e:
                print("  [WARN] Could not set parm {} on {}: {}".format(
                    karma_parm, new.path(), e
                ))

        node_map[a] = new
        old_nodes.append(a)

    print("Swapped {} nodes. Rewiring...\n".format(len(node_map)))

    # ================================================================
    # STEP 3: Replay connections
    # ================================================================
    rewired_in = 0
    rewired_out = 0
    failed = 0

    # Replay INPUT connections: src -> karma_node
    for old_node, conns in arnold_inputs.items():
        karma = node_map.get(old_node)

        if karma is None:
            continue

        for c in conns:
            src_node = c["src_node"]
            src_item = c["src_item"]

            # If the source was also replaced, use its new Karma node.
            if src_node in node_map:
                src_item = node_map[src_node]

            try:
                safe_set_input(
                    dst_item=karma,
                    dst_input_idx=c["dst_in_idx"],
                    src_item=src_item,
                    src_output_idx=c["src_out_idx"],
                    dst_input_name=c["dst_in_name"],
                    src_output_name=c["src_out_name"],
                )
                rewired_in += 1
            except Exception as e:
                failed += 1
                print("  [IN FAIL] {} -> {} input {}: {}".format(
                    safe_name(src_item),
                    karma.path(),
                    c["dst_in_idx"],
                    e,
                ))

    # Replay OUTPUT connections: karma_node -> dst
    for old_node, conns in arnold_outputs.items():
        karma = node_map.get(old_node)

        if karma is None:
            continue

        for c in conns:
            dst_node = c["dst_node"]
            dst_item = c["dst_item"]

            # If destination is also an Arnold node being swapped,
            # its input replay above already handled old -> new mapping.
            if dst_node in arnold_set:
                continue

            try:
                safe_set_input(
                    dst_item=dst_item,
                    dst_input_idx=c["dst_in_idx"],
                    src_item=karma,
                    src_output_idx=c["src_out_idx"],
                    dst_input_name=c["dst_in_name"],
                    src_output_name=c["src_out_name"],
                )
                rewired_out += 1
            except Exception as e:
                failed += 1
                print("  [OUT FAIL] {} -> {} input {}: {}".format(
                    karma.path(),
                    safe_name(dst_item),
                    c["dst_in_idx"],
                    e,
                ))

    # ================================================================
    # STEP 4: Cleanup old Arnold nodes
    # ================================================================
    for n in old_nodes:
        try:
            n.destroy()
        except Exception as e:
            print("  [WARN] Could not destroy {}: {}".format(
                safe_name(n), e
            ))

    try:
        matlib.layoutChildren()
    except Exception:
        pass
    hou.setUpdateMode(hou.updateMode.AutoUpdate)
    print("Done: {} swapped, {} inputs, {} outputs, {} failed".format(
        len(node_map),
        rewired_in,
        rewired_out,
        failed,
    ))


if __name__ == "__main__":
    main()