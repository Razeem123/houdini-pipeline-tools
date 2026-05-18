# Arnold map -> Karma MTLX map (crawl, swap, replay)
# KEY: hou.NodeConnection — inputNode() = upstream source, outputNode() = downstream dst
# Houdini 21: setInput(input_index, source_node [, output_index])

import hou

NODE_MAP = {
    "arnold::mtlximage":       "mtlxtiledimage",
    "arnold::mtlxcolor_correct": "mtlxcolorcorrect",
    "arnold::mtlxnormal_map":  "mtlxnormalmap",
    "arnold::mtlxbump2d":      "mtlxnormalmap",
}

PARAM_MAP = {
    "mtlxtiledimage":    {"filename": "file", "color_space": "color_space"},
    "mtlxcolorcorrect":  {"gamma": "gamma", "gain": "gain", "offset": "offset"},
    "mtlxinvert":        {},
    "mtlxnormalmap":     {"intensity": "scale"},
}

def crawl(parent):
    nodes = []
    stack = list(parent.children())
    while stack:
        n = stack.pop()
        nodes.append(n)
        try:
            stack.extend(n.children())
        except:
            pass
    return nodes

def main():
    sel = hou.selectedNodes()
    if not sel:
        hou.ui.displayMessage("Select a Material Library node.")
        return

    matlib = sel[0]
    if "materiallibrary" not in matlib.type().name().lower():
        hou.ui.displayMessage("Not a Material Library.")
        return

    all_nodes = crawl(matlib)
    arnold_nodes = [n for n in all_nodes if n.type().name() in NODE_MAP]
    arnold_set = set(arnold_nodes)

    if not arnold_nodes:
        hou.ui.displayMessage("No Arnold map nodes found.")
        return

    print(f"Found {len(arnold_nodes)} Arnold nodes\n")

    # ================================================================
    # STEP 1: Crawl — record connections from/to Arnold nodes
    # KEY FIX: outputConnections() returns conns where:
    #   conn.inputNode()    = upstream (the Arnold node itself)
    #   conn.outputNode()   = downstream (who Arnold feeds)
    #   conn.outputIndex()  = Arnold's output socket
    #   conn.inputIndex()   = downstream's input socket
    # ================================================================
    arnold_inputs = {}   # arnold -> [{src_node, src_out_idx, dst_in_idx}]
    arnold_outputs = {}  # arnold -> [{dst_node, src_out_idx, dst_in_idx}]

    for a in arnold_nodes:
        # Inputs: what feeds INTO this Arnold node?
        ins = []
        for conn in a.inputConnections():
            ins.append({
                "src_node": conn.inputNode(),    # upstream source
                "src_out_idx": conn.outputIndex(),
                "dst_in_idx": conn.inputIndex(),
            })
        arnold_inputs[a] = ins

        # Outputs: where does this Arnold node feed?
        outs = []
        for conn in a.outputConnections():
            outs.append({
                "dst_node": conn.outputNode(),    # downstream destination
                "src_out_idx": conn.outputIndex(),
                "dst_in_idx": conn.inputIndex(),
            })
        arnold_outputs[a] = outs

    total_in = sum(len(v) for v in arnold_inputs.values())
    total_out = sum(len(v) for v in arnold_outputs.values())
    print(f"Crawled: {total_in} inputs, {total_out} outputs\n")

    # ================================================================
    # STEP 2: Swap — rename Arnold, create Karma
    # ================================================================
    node_map = {}  # old_arnold_node -> new_karma_node
    old_nodes = []

    for a in arnold_nodes:
        src_type = a.type().name()
        dst_type = NODE_MAP[src_type]
        parent = a.parent()
        name = a.name()
        pos = a.position()

        # Save params
        saved = {}
        for ap, kp in PARAM_MAP.get(dst_type, {}).items():
            p = a.parm(ap)
            if p:
                try:
                    t = a.parmTuple(ap)
                    saved[kp] = t.eval() if t else p.eval()
                except:
                    pass

        # Rename old
        try:
            a.setName(name + "_old", unique_name=True)
            old_nodes.append(a)
        except:
            pass

        # Create Karma
        try:
            new = parent.createNode(dst_type, node_name=name)
        except Exception as e:
            print(f"  [ERR] {dst_type}: {e}")
            continue
        new.setPosition(pos)
        try:
            new.setColor(a.color())
        except:
            pass
        for kp, val in saved.items():
            try:
                t = new.parmTuple(kp)
                (t.set(val) if t else new.parm(kp).set(val))
            except:
                pass

        node_map[a] = new

    print(f"Swapped {len(node_map)} nodes. Rewiring...\n")

    # ================================================================
    # STEP 3: Replay connections
    # H21: setInput(node, input_index [, output_index])
    # ================================================================
    rewired_in = 0
    rewired_out = 0
    failed = 0

    # Inputs: src -> karma (if src was Arnold, use its Karma replacement)
    for old_node, conns in arnold_inputs.items():
        karma = node_map.get(old_node)
        if not karma:
            continue
        for c in conns:
            src = c["src_node"]
            if src in node_map:
                src = node_map[src]
            try:
                karma.setInput(c["dst_in_idx"], src, c["src_out_idx"])
                rewired_in += 1
            except Exception as e:
                failed += 1
                print(f"  [IN] {src.name()} -> {karma.name()}#{c['dst_in_idx']}: {e}")

    # Outputs: karma -> dst (skip if dst is also Arnold, input replay handles it)
    for old_node, conns in arnold_outputs.items():
        karma = node_map.get(old_node)
        if not karma:
            continue
        for c in conns:
            dst = c["dst_node"]
            if dst in arnold_set:
                continue
            try:
                dst.setInput(c["dst_in_idx"], karma, c["src_out_idx"])
                rewired_out += 1
            except Exception as e:
                failed += 1
                print(f"  [OUT] {karma.name()} -> {dst.name()}#{c['dst_in_idx']}: {e}")

    # ================================================================
    # STEP 4: Cleanup
    # ================================================================
    for n in old_nodes:
        try:
            n.destroy()
        except:
            pass

    try:
        matlib.layoutChildren()
    except:
        pass

    print(f"Done: {len(node_map)} swapped, {rewired_in} inputs, {rewired_out} outputs, {failed} failed")

if __name__ == "__main__":
    main()
