import yaml
from yaml.loader import SafeLoader
import os
import logging
import re

log = logging.getLogger("cfg")


class MetadataLoader(SafeLoader):
    def __init__(self, stream, filename=None, *args, **kwargs):
        super().__init__(stream, *args, **kwargs)
        self.metadata = {}
        self.filename = filename

    def construct_mapping(self, node, deep=False):
        mapping = {}
        metadata_mapping = {}
        first_line = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=True)
            # A repeated key is an error, not a silent last-wins: a hand
            # merge of two versions of a file yields one (AER-8626).
            if key in first_line:
                raise ValueError(
                    f"Duplicate key '{key}' on line {key_node.start_mark.line + 1}, "
                    f"column {key_node.start_mark.column + 1} in file "
                    f"'{self.filename}' (first on line {first_line[key]})"
                )
            first_line[key] = key_node.start_mark.line + 1
            value = self.construct_object(value_node, deep=True)

            # Store metadata for the key
            key_meta = {
                "line": key_node.start_mark.line + 1,
                "column": key_node.start_mark.column + 1,
                "file": self.filename,
            }

            # Store metadata for the value
            value_meta = {
                "line": value_node.start_mark.line + 1,
                "column": value_node.start_mark.column + 1,
                "file": self.filename,
            }

            # Ensure nested metadata structure
            metadata_mapping[f".__{key}__."] = key_meta
            metadata_mapping[f".__{key}__."]["value_meta"] = value_meta

            if isinstance(value_node, yaml.MappingNode):
                # Recurse into nested structures
                nested_mapping, nested_metadata = (
                    self.construct_mapping_with_metadata(value_node)
                )
                mapping[key] = nested_mapping
                metadata_mapping[key] = nested_metadata
            elif isinstance(value_node, yaml.SequenceNode):
                # Handle lists explicitly
                list_values = []
                list_metadata = {}
                for index, item_node in enumerate(value_node.value):
                    item_value = self.construct_object(item_node, deep=True)
                    list_values.append(item_value)

                    # Derive metadata for list items
                    item_meta = {
                        "line": item_node.start_mark.line + 1,
                        "column": item_node.start_mark.column + 1,
                        "file": self.filename,
                    }

                    if isinstance(item_node, yaml.MappingNode):
                        nested_mapping, nested_metadata = (
                            self.construct_mapping_with_metadata(item_node)
                        )
                        list_metadata[index] = nested_metadata
                        list_metadata[f".__{index}__."] = item_meta
                    else:
                        list_metadata[index] = {
                            **item_meta,
                            "value_meta": item_meta,
                        }
                mapping[key] = list_values
                metadata_mapping[key] = list_metadata
            else:
                mapping[key] = value
        self.metadata.update(metadata_mapping)
        return mapping

    def construct_mapping_with_metadata(self, node):
        previous_metadata = self.metadata
        self.metadata = {}
        mapping = self.construct_mapping(node, deep=True)
        metadata = self.metadata
        self.metadata = previous_metadata
        return mapping, metadata

#    def construct_yaml_map(self, node):
#        data = super().construct_yaml_map(node)
#        data.update(self.construct_mapping(node))
#        return data

    def get_data(self):
        # A file that does not parse stops the load with its name, rather
        # than loading as an empty config.  An empty file is still {}.
        try:
            node = self.get_single_node()
            if node is None:
                return {}
            return self.construct_document(node)
        except yaml.YAMLError as e:
            raise ValueError(f"Cannot parse '{self.filename}': {e}") from e

    def get_metadata(self):
        return self.metadata


# Function to parse YAML and extract data and metadata
def parse_yaml_with_metadata(yaml_string, filename=None):
    if isinstance(yaml_string, str):
        stream = yaml_string
    else:
        stream = yaml_string.read()

    loader = MetadataLoader(stream, filename=filename)
    data = loader.get_data()
    metadata = loader.get_metadata()

    return data, metadata


# A site's changes to a shipped config file go in <file>.custom beside it, so
# the shipped file stays unedited and the updater keeps refreshing it.
OVERLAY_SUFFIX = ".custom"

# The overlays applied since start: (overlay path, the list keys it replaced).
applied_overlays = []
# While the server holds them, overlay notes wait here for its logging setup.
_held_notes = None


def hold_overlay_log():
    global _held_notes
    _held_notes = []


def release_overlay_log():
    global _held_notes
    held, _held_notes = _held_notes or [], None
    for note in held:
        log.warning(note)


def _note(message):
    if _held_notes is None:
        log.warning(message)
    else:
        _held_notes.append(message)


def merge_dict(dest, override, dest_meta=None, override_meta=None, lists=None, _path=()):
    """Lay override over dest, in place.  Mappings merge key by key; anything
    else, a list or a null included, replaces.  With both metadata trees, an
    overlaid value keeps the line and file it came from.  lists, if given,
    collects the dotted path of every shipped value a list replaced: the site
    owns that list whole from then on."""
    for k, v in override.items():
        if k in dest and isinstance(dest[k], dict) and isinstance(v, dict):
            sub_dest = dest_meta.get(k) if dest_meta is not None else None
            sub_over = override_meta.get(k) if override_meta is not None else None
            if sub_dest is None or sub_over is None:
                sub_dest = sub_over = None
            merge_dict(dest[k], v, sub_dest, sub_over, lists, _path + (k,))
            continue
        if lists is not None and k in dest and isinstance(v, list):
            lists.append(".".join(str(p) for p in _path + (k,)))
        dest[k] = v
        if dest_meta is not None and override_meta is not None:
            key_meta = f".__{k}__."
            if key_meta in override_meta:
                dest_meta[key_meta] = override_meta[key_meta]
            if k in override_meta:
                dest_meta[k] = override_meta[k]
            else:
                dest_meta.pop(k, None)


def load_file(path):
    """(data, metadata) of the config file at path, with <path>.custom laid
    over it when that exists.  Includes are not resolved here: an overlay can
    change an include, and an included file takes its own overlay."""
    with open(path) as f:
        data, meta = parse_yaml_with_metadata(f, path)
    overlay = path + OVERLAY_SUFFIX
    if not os.path.isfile(overlay):
        return data, meta
    with open(overlay) as f:
        over, over_meta = parse_yaml_with_metadata(f, overlay)
    if not isinstance(over, dict):
        raise ValueError(f"Overlay '{overlay}' must be a mapping of keys to lay over '{path}'")
    if not isinstance(data, dict):
        raise ValueError(f"'{path}' is not a mapping, so '{overlay}' cannot be laid over it")
    lists = []
    merge_dict(data, over, meta, over_meta, lists)
    applied_overlays.append((overlay, lists))
    note = f"Config overlay applied: '{overlay}'"
    if lists:
        note += "; it replaces these lists in full: " + ", ".join(lists)
    _note(note)
    return data, meta


def from_yaml(
    fs, bpath=None, fname=None, cfg=None, cfg_meta=None, bc=None, bcsource=None, preferences=None, metadata=None
):
    # An empty mapping (key: {}) is a config that was passed, not a missing one
    if cfg is None:
        if isinstance(fs, str):
            # Must be a string of yaml or a filename
            if os.path.isfile(fs):
                # It is a filename
                fname = fs
                fpath = os.path.dirname(fname)
                if not bpath:
                    bpath = fpath
                cfg, cfg_meta = load_file(fname)

                if bc is None:
                    bc = []
                if bcsource is None:
                    bcsource='was the first file to load'

                bc.append((fname, bcsource))
                bccount = sum(1 for t in bc if t[0] == fname)
                if bccount > 2 or len(bc) > 500:
                    output = "Include loop detected, Breadcrumbs:\n"
                    bold_start = "==>"
                    bold_end = "<=="
                    count = 0
                    prevcount = 0
                    for cindex,crumb in enumerate(bc):
                        filename=crumb[0]
                        cmessage=crumb[1]
                        if filename == fname:
                            filename = f"{bold_start}{crumb[0]}{bold_end}"
                            count += 1
                        if count > prevcount:
                            prevcount = count
                            if count > 1:
                                cmessage = re.sub(
                                    r"'(.*?)'",
                                    rf"'{bold_start}\1{bold_end}'",
                                    cmessage
                                )
                        output = output + f"{cindex:3} {filename} {cmessage}\n"
                    raise ValueError(output)

            else:
                # Must be a yaml string
                if bpath is None:
                    bpath = os.getcwd()
                fpath = bpath
                if fname is None:
                    fname = bpath + "/<unknown>"
                cfg, cfg_meta = parse_yaml_with_metadata(fs, fname)
        else:
            # should be a stream
            if hasattr(fs, "read"):  # pragma: no cover
                fname = getattr(fs, "name", "<unknown>")  # Use stream name if it exists
                fpath = os.path.dirname(fname)
                if not bpath:
                    bpath = fpath
                cfg, cfg_meta = parse_yaml_with_metadata(fs, fname)
    else:
        #when cfg is set fs is always a filename, or at least should be
        fname = fs
        fpath = os.path.dirname(fname)

    new_meta = {}
    new = {}
    if hasattr(cfg, "items"):
        for key, val in cfg.items():
            if key == "include":
                if isinstance(val, str):
                    files = [val]
                elif isinstance(val, list):
                    files = val
                else:
                    raise ValueError(message(f"include in {fname} must be string or array",cfg_meta,key,True))
                # Process include(s)
                for findex, f in enumerate(files):
                    log.debug(f"checking include file '{f}' from key:{key}")
                    # Check if file relative to current file
                    ifile = fpath + "/" + f
                    bcsource = message(f"was referenced",cfg_meta,key,True)
                    if not os.path.exists(ifile):
                        log.debug(f"checking include file '{f}' from key:{key} not found at '{ifile}'")
                        # Use base path
                        ifile = bpath + "/" + f
                    if not os.path.exists(ifile):
                        log.debug(f"checking include file '{f}' from key:{key} not found at '{ifile}'")
                        # Check preferences
                        #print(preferences)
                        if preferences is not None and "includes" in preferences:
                            log.debug(f"checking include file '{f}' from key:{key} checking preferences")
                            pfile = preferences["includes"].get(f, False)
                            if pfile is not False:
                                ifile = fpath + "/" + pfile
                                if not os.path.exists(ifile):
                                    ifile = bpath + "/" + pfile
                                    if not os.path.exists(ifile):
                                        if isinstance(val, str):
                                            raise ValueError(message(f"Cannot find include: '{pfile}' from preferences '{val}'",cfg_meta, key, True))
                                        else:
                                            raise ValueError(message(f"Cannot find include: '{pfile}' from preferences '{val[findex]}'",cfg_meta['include'], findex, True))
                                    else:
                                        if not isinstance(val, str):
                                            # May never get here
                                            bcsource = message(f"was referenced",cfg_meta['include'],findex,True)
                        else:
                            if isinstance(val, str):
                                raise ValueError(message(f"Cannot find include: '{f}'", cfg_meta, key, True))
                            else:
                                raise ValueError(message(f"Cannot find include: '{f}'", cfg_meta['include'], findex , True))
                    sub, sub_meta = from_yaml(
                        ifile, bpath, bc=bc, bcsource=bcsource, preferences=preferences, metadata=True
                    )
                    if hasattr(sub, "items"):
                        log.debug(f"Processing items from file '{ifile}' from key:{key}")
                        for k, v in sub.items():
                            new[k] = v
                            new_meta[k] = sub_meta[k]
                            if f".__{k}__." in sub_meta:
                                new_meta[f".__{k}__."] = sub_meta[f".__{k}__."]
                    else:
                        raise Exception(f"Include {val} from {fname} is invalid")
            elif isinstance(val, dict):
                # Here we feed the dict into from_yaml
                # to process any includes that might be in the dict
                
                log.debug(f"Process include with from_yaml, key:{key} val:{val}")
                new_meta[f".__{key}__."] = cfg_meta[f".__{key}__."]
                new[key], new_meta[key] = from_yaml(
                    fs=fname,
                    bpath=bpath,
                    cfg=val,
                    cfg_meta=cfg_meta[key],
                    bc=bc,
                    preferences=preferences,
                    metadata=True,
                )
                #print(new_meta[key])
            elif isinstance(val, list):
                new[key] = []
                new_meta[key] = {}
                # Included array elements
                for lindex, l in enumerate(val):
                    if isinstance(l, dict):
                        if "include" in l:
                            ifile = fpath + "/" + l["include"]
                            if not os.path.exists(ifile):
                                # Use base path
                                ifile = bpath + "/" + l["include"]
                            if not os.path.exists(ifile):
                                # Check preferences
                                if preferences is not None and "includes" in preferences:
                                    pfile = preferences["includes"].get(
                                        l["include"], False
                                    )
                                    if pfile:
                                        ifile = fpath + "/" + pfile
                                        if not os.path.exists(ifile):
                                            ifile = bpath + "/" + pfile
                                            if not os.path.exists(ifile):
                                                raise Exception(
                                                    f"Cannot find include: {f}" #TODO
                                                )
                                else:
                                    raise ValueError(message(f"Cannot find include: '{l['include']}'", cfg_meta, 'include', True )) # TODO
                            # Need to update this for metadata
                            litems, cfg_litems = load_file(ifile)
                            if "items" in litems:
                                if litems["items"] is not None:
                                    for ax, a in enumerate(litems["items"]):
                                        new[key].append(a)
                                        new_meta[key] = cfg_litems["items"][ax]
                                        new_meta[f".__{key}__."] = cfg_litems["items"][
                                            ax
                                        ]
                            else:
                                raise Exception(
                                    f"Error in {ifile}\nWhen including list items they need listed under 'items:' in the include file" # TODO
                                )
                        else:
                            new[key].append(l)
                            new_meta[key][lindex] = cfg_meta[key][lindex]
                            new_meta[key][f".__{lindex}__."] = cfg_meta[key][
                                f".__{lindex}__."
                            ]
                    else:
                        new[key].append(l)
                        if lindex in cfg_meta[key]:
                            new_meta[key][lindex] = cfg_meta[key][lindex]
                            new_meta[key][f".__{lindex}__."] = cfg_meta[key][lindex]
                        elif f".__{lindex}__." in cfg_meta[key]:
                            # This might always happen and nver get to the lse below
                            new_meta[key][f".__{lindex}__."] = cfg_meta[key][
                                f".__{lindex}__."
                            ]
                        else:
                            new_meta[key][f".__{lindex}__."] = cfg_meta[key]

            else:
                # Save existing
                new[key] = val
                new_meta[key] = cfg_meta[f".__{key}__."]
    if metadata is True:
        #print("meta")
        return (new, new_meta)
    else:
        #print("no meta")
        return new


def message(message, key, index, value=None):
    if value:
        if f".__{index}__." in key:
            return f'{message} on line {key[f".__{index}__."]["value_meta"]["line"]}, column {key[f".__{index}__."]["value_meta"]["column"]} in file \'{key[f".__{index}__."]["value_meta"]["file"]}\''
        else:
            return f'{message} on line {key[index]["value_meta"]["line"]}, column {key[index]["value_meta"]["column"]} in file \'{key[index]["value_meta"]["file"]}\''
    else:
        if f".__{index}__." in key:
            return f'{message} on line {key[f".__{index}__."]["line"]}, column {key[f".__{index}__."]["column"]} in file \'{key[f".__{index}__."]["file"]}\''
        else:
            # It is possible this never happens
            return f'{message} on line {key[index]["line"]}, column {key[index]["column"]} in file \'{key[index]["file"]}\''
