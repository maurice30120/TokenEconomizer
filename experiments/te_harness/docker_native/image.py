"""The pinned native image: build it once per pin set, seed its plugin install, prove it.

Design D1/D5: `experiments/docker/vibe-native/Dockerfile`, built with the pins from
`pins.json` and the plugin produced by `scripts/build_plugin.py --vibe`. The build context is
assembled in the run directory rather than the checkout, so a run never leaves build output
behind and the plugin in the image is exactly the one this checkout produces at this commit.

Nothing here passes a secret: the image takes no credential argument, the scripted provider
(design D2) is what answers the CLI, and the only environment the containers carry is the
pins' paths. `require_docker` is the first refusal of the lane -- without a daemon the run does
not silently happen on the host.
"""
import os
import re
import shutil
import subprocess
import sys

from .pins import NativeRefusal

IMAGE_NAME = "tokeneconomizer-vibe-native"
# The hook types the plugin's Vibe manifest declares; the image is only usable if the install
# Vibe will read has all of them (`plugin/vibe/ai.mistral.vibe/hooks.toml`).
HOOK_TYPES = ("session_start", "pre_agent", "post_tool", "post_agent", "session_end")
_HOOK_TYPE = re.compile(r'type\s*=\s*"([a-z_]+)"')


def docker(args, binary="docker", timeout=900, check=True):
    """Run one docker command. A failure carries the tail of what docker said."""
    done = subprocess.run([binary] + list(args), capture_output=True, text=True, timeout=timeout)
    if check and done.returncode != 0:
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-6:]
        raise NativeRefusal(f"docker {' '.join(args[:2])} failed: {' | '.join(tail)}",
                            code="docker-failed")
    return done


def require_docker(binary="docker"):
    """A daemon we can talk to, or a refusal naming it (design D5)."""
    try:
        done = subprocess.run([binary, "version", "--format", "{{.Server.Version}}"],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise NativeRefusal(f"no docker: {binary} is not usable ({e})", code="no-docker")
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        raise NativeRefusal(f"no docker: `{binary} version` failed "
                            f"({detail[-1] if detail else 'no output'})", code="no-docker")
    return done.stdout.strip()


def checkout_root(root=None):
    """The repository this package lives in: `scripts/build_plugin.py` is run from there.

    `experiments/te_harness/docker_native/image.py` -> four levels up is the checkout.
    """
    return root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))


def image_tag(pins):
    """One tag per static pin set; the floating CLI's actual version is attested separately."""
    return f"{IMAGE_NAME}:{pins.fingerprint()[:12]}"


def build_context(pins, run_dir, root=None):
    """Assemble the build context: this Dockerfile, the provider entry point, the plugin.

    The plugin is built by the pinned command (`plugin_build`), so the image cannot carry a
    plugin the checkout does not produce; its absence is a refusal, not a fallback.
    """
    root = checkout_root(root)
    context = os.path.join(run_dir, "build")
    if os.path.isdir(context):
        shutil.rmtree(context)
    os.makedirs(context)
    shutil.copyfile(os.path.join(root, "experiments", "docker", "vibe-native", "Dockerfile"),
                    os.path.join(context, "Dockerfile"))
    shutil.copyfile(os.path.join(root, "experiments", "docker", "provider_server.py"),
                    os.path.join(context, "provider_server.py"))
    script, extra = pins.plugin_build[0], list(pins.plugin_build[1:])
    done = subprocess.run([sys.executable, os.path.join(root, script)] + extra
                          + ["--out", os.path.join(context, "plugin")],
                          capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise NativeRefusal(f"the plugin build failed: "
                            f"{(done.stderr or done.stdout).strip().splitlines()[-3:]}",
                            code="no-plugin")
    built = os.path.join(context, "plugin", "tokeneconomizer")
    if not os.path.isdir(built):
        raise NativeRefusal(f"the plugin build produced no {built}", code="no-plugin")
    return context


def vibe_build_args(expected_cli_version):
    """Leave resolution to the installer only until the run has observed a release."""
    if expected_cli_version is None:
        return []
    from te_harness.vibe import version_core

    release = version_core(expected_cli_version).removeprefix("vibe ")
    return ["--build-arg", f"VIBE_SPEC=mistral-vibe=={release}"]


def build_image(pins, run_dir, binary="docker", root=None, reuse=False, log=print,
                expected_cli_version=None):
    """Build the image and return its tag, resolving the floating CLI afresh by default.

    Always submit this checkout's context to Docker. `--no-cache` is the default because a
    cached `pip install mistral-vibe` layer would otherwise keep an older CLI after a new stable
    release. `reuse=True` is an explicit offline/reproducibility choice, not a latest-channel
    build; the image's own `vibe --version` remains the evidence of what it contains.
    """
    tag = image_tag(pins)
    context = build_context(pins, run_dir, root=root)
    log(f"building {tag} from {pins.base_image}")
    docker(["build", *([] if reuse else ["--no-cache"]), "-t", tag,
            *vibe_build_args(expected_cli_version),
            "--build-arg", f"BASE_IMAGE={pins.base_image}",
            "--build-arg", f"PYTHON_VERSION={pins.python}",
            "-f", os.path.join(context, "Dockerfile"), context],
           binary=binary, timeout=3600)
    log(f"image {tag} built")
    return tag


def seed_plugin_install(image, pins, run_dir, binary="docker", vibe=None):
    """Copy the image's plugin install into the session's `$VIBE_HOME`.

    `$VIBE_HOME` is a bind mount (design D3), so it shadows the image's `/vibe`: the install
    Vibe actually reads has to be in the run directory too. Copying it from the image keeps one
    source of truth -- the image's own layer -- instead of building the bundle twice. `vibe` is
    the home to seed when it is not the run directory's own: a Series (#141) has one install
    for all of its containers, and seeds it once.
    """
    vibe = vibe or os.path.join(run_dir, "vibe")
    plugins = os.path.join(vibe, "plugins")
    os.makedirs(plugins, exist_ok=True)
    target = os.path.join(plugins, "tokeneconomizer")
    if os.path.isdir(target):
        shutil.rmtree(target)
    seed = f"te-seed-{os.path.basename(os.path.dirname(vibe))}"[:63]
    docker(["rm", "-f", seed], binary=binary, check=False, timeout=120)
    docker(["create", "--name", seed, image], binary=binary, timeout=300)
    try:
        docker(["cp", f"{seed}:{pins.plugin_dir}/.", target], binary=binary, timeout=300)
    finally:
        docker(["rm", "-f", seed], binary=binary, check=False, timeout=120)
    return target


def require_plugin_install(plugin_dir):
    """The install Vibe will read is there, or a refusal (design D5)."""
    manifest = os.path.join(plugin_dir, "plugin.json")
    hooks = os.path.join(plugin_dir, "ai.mistral.vibe", "hooks.toml")
    if not os.path.isfile(manifest):
        raise NativeRefusal(f"no plugin install: {manifest} is absent", code="no-plugin")
    if not os.path.isfile(hooks):
        raise NativeRefusal(f"no plugin install: {hooks} is absent", code="no-plugin")
    return hooks


def hook_types_in(hooks_toml):
    """The hook types a `hooks.toml` text declares, in file order.

    Split out so an attestation that has already read the file (#121) and the image path that
    reads it from disk cannot disagree about which hooks a manifest registers.
    """
    return tuple(_HOOK_TYPE.findall(hooks_toml or ""))


def hook_types(hooks_path):
    """The hook types a `hooks.toml` declares, in file order."""
    with open(hooks_path, encoding="utf-8") as stream:
        return hook_types_in(stream.read())


def require_hooks(plugin_dir, expected=HOOK_TYPES):
    """Every hook the plugin declares must be registered in the install under test.

    Design D5 and ticket #140: "the real hooks are registered and triggered in the container".
    Registration is read from the installed manifest -- the file Vibe packages -- because a
    run whose install lost a hook is a run whose learning silently stops.
    """
    hooks = require_plugin_install(plugin_dir)
    found = hook_types(hooks)
    missing = [t for t in expected if t not in found]
    if missing:
        raise NativeRefusal(f"unregistered hooks: {hooks} lacks {', '.join(missing)}",
                            code="unregistered-hooks")
    return found

