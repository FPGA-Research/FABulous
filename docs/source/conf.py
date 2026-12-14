# Configuration file for the Sphinx documentation builder.

import os
import sys
from importlib import import_module
from pathlib import Path

_source_root = Path(__file__).resolve().parent
if _source_root.as_posix() not in sys.path:
    sys.path.insert(0, _source_root.as_posix())

from conf_helper import get_display_version, get_version

# -- Project information

project = "FABulous: An easy-to-use, silicon-proven (e)FPGA generator with an integrated CAD toolchain 🏗️"
copyright = "2021, University of Manchester"
author = "Jing, Nguyen, Bea, Bardia, Dirk"

version = get_version()
release = version
display_version = get_display_version(version)
project_name = "FABulous"
project_tagline = "An easy-to-use, silicon-proven (e)FPGA generator with an integrated CAD toolchain 🏗️"


# -- General configuration

# Ensure the repository root is importable so `import FABulous.*` works as a
# proper package (and doesn't get shadowed by FABulous.py).
_repo_root = Path(__file__).resolve().parents[2].as_posix()
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)

# Add _ext directory to path for custom extensions
_ext_dir = Path(__file__).resolve().parent / "_ext"
if _ext_dir.as_posix() not in sys.path:
    sys.path.insert(0, _ext_dir.as_posix())

prepare_autoapi_jinja_env = import_module(
    "docstring_renderer"
).prepare_autoapi_jinja_env
format_annotation_for_rst = import_module(
    "docstring_renderer"
).format_annotation_for_rst

extensions = [
    # Core Sphinx extensions (scikit-learn style)
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.duration",
    "sphinx.ext.doctest",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx.ext.imgconverter",
    # Modern documentation automation
    "autoapi.extension",  # Keep existing AutoAPI
    # Enhanced documentation features (scikit-learn additions)
    "myst_parser",  # Markdown support
    "sphinx_design",  # Modern UI components
    "sphinxext.opengraph",  # Social media cards
    "sphinx_copybutton",  # Copy code button
    "sphinx_remove_toctrees",  # Clean up AutoAPI navigation noise
    "sphinx_prompt",
    # Utility extensions
    "sphinxcontrib.bibtex",
    "sphinx_llm.txt",
    "sphinxcontrib.mermaid",
    "sphinxcontrib.wavedrom",
    # Custom FABulous extensions
    "generate_repl_docs",
    "generate_configvar_docs",
    "generate_gds_variable_docs",
]

myst_enable_extensions = [
    "colon_fence",
]

# Render WaveJSON to an SVG at build time rather than shipping the wavedrom.com
# client-side renderer, so the diagrams survive an offline or PDF build.
wavedrom_html_jsinline = False
render_using_wavedrompy = True

intersphinx_mapping = {
    "python": ("https://docs.python.org/3/", None),
    "sphinx": ("https://www.sphinx-doc.org/en/master/", None),
    "cmd2": ("https://cmd2.readthedocs.io/en/latest/", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    "pandas": ("https://pandas.pydata.org/docs/", None),
    "requests": ("https://docs.python-requests.org/en/master/", None),
    "pydantic": ("https://docs.pydantic.dev/latest/", None),
    # Additional scikit-learn style mappings
    "scipy": ("https://docs.scipy.org/doc/scipy/", None),
    "matplotlib": ("https://matplotlib.org/stable/", None),
}

# Enable cross-references within the project
autodoc_typehints_format = "short"
intersphinx_disabled_domains = ["std"]

# Make Sphinx resolve all cross-references
nitpicky = False  # Disabled to avoid noisy warnings, type aliases still work
python_use_unqualified_type_names = True

# Type alias mappings for common types that cause reference warnings
autodoc_type_aliases = {
    "optional": "typing.Optional",
    "Path": "pathlib.Path",
    "Object": "object",
    "callable": "typing.Callable",
    "Ellipsis": "type(Ellipsis)",
}

# Add additional paths for module resolution
add_module_names = False

templates_path = ["_templates"]

# FABulous package is installed as a dependency in the docs environment

napoleon_google_docstring = False
napoleon_numpy_docstring = True
napoleon_include_init_with_doc = False
napoleon_include_private_with_doc = False
napoleon_include_special_with_doc = True
napoleon_use_admonition_for_examples = False
napoleon_use_admonition_for_notes = False
napoleon_use_admonition_for_references = False
napoleon_use_ivar = (
    True  # Use :ivar: instead of .. attribute:: to avoid duplicate warnings
)
napoleon_use_param = True
napoleon_use_rtype = True
napoleon_preprocess_types = False
napoleon_type_aliases = None
napoleon_attr_annotations = True
napoleon_custom_sections = [
    ("Command line arguments", "Parameters"),
    ("Params", "Parameters"),
    ("Verilog", "Other"),
    ("VHDL", "Other"),
]

# -- Mock imports for documentation build
autodoc_mock_imports = [
    # External dependencies that aren't available in docs environment
    "numpy",
    "pandas",
    "matplotlib",
    "networkx",
    "lxml",
    "typing_extensions",
    "loguru",
    "cmd2",
    "dotenv",
    "bitarray",
    "requests",
    "pydantic",
    "pydantic_settings",
    "rich",
    "textx",
    "arpeggio",
]

# Configure autodoc to avoid dataclass field duplication
autodoc_default_options = {
    "members": True,
    "undoc-members": False,
    "show-inheritance": True,
    "special-members": False,
    "inherited-members": False,
}

# Prevent autodoc from automatically documenting modules
autodoc_member_order = "alphabetical"

# Prevent duplicate object warnings from autosummary
autodoc_typehints = "description"
autodoc_typehints_description_target = "documented"
autodoc_preserve_defaults = True
autodoc_member_order = "alphabetical"
autodoc_class_signature = "mixed"
autodoc_inherit_docstrings = True

# Configuration for sphinx-autodoc-typehints extension
typehints_fully_qualified = False  # Use short names when possible
typehints_document_rtype = False  # Keep return types in the signature only
typehints_use_signature = True  # Show types in signature
typehints_use_signature_return = True  # Show return types in signature
typehints_use_rtype = False  # Do not add return types to docstring bodies
always_document_param_types = True  # Always show parameter types
typehints_formatter = format_annotation_for_rst

# Enhanced intersphinx mapping for better cross-references
intersphinx_mapping.update(
    {
        "numpy": ("https://numpy.org/doc/stable/", None),
        "pandas": ("https://pandas.pydata.org/docs/", None),
    }
)

# Modern Sphinx configuration
html_title = f"{project} v{version}"
html_short_title = project_name
html_context = {
    "sidebar_project_name": project_name,
    "sidebar_project_tagline": project_tagline,
    "sidebar_version_tag": f"v{display_version}",
}

# OpenGraph configuration for social media previews
ogp_site_url = "https://fabulous.readthedocs.io/en/latest/"
ogp_site_name = "FABulous: Open-Source Embedded FPGA Framework"
ogp_description_length = 200
ogp_image = "_static/figs/FABulouslogo_wide_2.png"
# Rendering a matplotlib social-card PNG per HTML/AutoAPI page adds ~1-2 min to
# PR doc checks; keep it enabled on Read the Docs where the cards are published.
ogp_social_cards = {
    "enable": os.environ.get("READTHEDOCS") == "True",
    "image": "_static/figs/FABulouslogo_wide_2.png",
}

# JSON-LD structured data for search engines and LLM crawlers
_jsonld = {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    "name": "FABulous",
    "description": "An open-source embedded FPGA (eFPGA) framework for generating silicon-proven FPGA fabrics, with a full-stack toolchain from CSV-based fabric definition to GDSII.",
    "applicationCategory": "DeveloperApplication",
    "operatingSystem": "Linux, macOS",
    "license": "https://opensource.org/licenses/Apache-2.0",
    "url": "https://github.com/FPGA-Research/FABulous",
    "downloadUrl": "https://pypi.org/project/fabulous-fpga/",
    "softwareRequirements": "Python >= 3.12",
    "author": {
        "@type": "Organization",
        "name": "Novel Computing Technologies Group, University of Heidelberg",
        "url": "https://github.com/FPGA-Research",
    },
}

import json as _json

html_context["jsonld"] = _json.dumps(_jsonld)

# -- AutoAPI Configuration (Modern replacement for autosummary)
autoapi_type = "python"
autoapi_dirs = ["../../fabulous"]  # Path to source code
autoapi_root = "generated_doc"  # Directory name for generated docs (consistent with existing setup)
autoapi_keep_files = True  # Keep generated .rst files for debugging
autoapi_generate_api_docs = True
autoapi_template_dir = "_templates/autoapi"
autoapi_ignore = [
    # Project templates are not API; the package itself is, as code imports it.
    "**/fabric_files/*/**",
]
autoapi_add_toctree_entry = (
    True  # Auto-insert AutoAPI index into our main toctree to reduce toc.not_included
)


def autoapi_skip_member(app, what, name, obj, skip, options):
    """Skip attribute objects to avoid duplicate descriptions.

    Attributes are documented in class docstrings; methods/functions are grouped via
    template.
    """
    # NOTE: Keep this in for future use
    # # Debug: Print what's being processed
    # if 'custom_exception' in str(obj):
    #     print(f"DEBUG: Processing {what} {name} in custom_exception, skip={skip}")

    if what == "attribute":
        return True
    return skip


autoapi_options = [
    "members",
    "undoc-members",
    "show-inheritance",
    "show-module-summary",
]
autoapi_prepare_jinja_env = prepare_autoapi_jinja_env

# Custom AutoAPI configuration
autoapi_python_class_content = (
    "both"  # Include both class and __init__ docs (scikit-learn style)
)
autoapi_member_order = "alphabetical"
autoapi_own_page_level = (
    "module"  # Each module gets its own page (avoid nested class toctree issues)
)

# Additional configuration for better navigation integration
# remove_from_toctrees = ["generated_doc/FABulous/*/index.rst"]  # Disabled to ensure content accessibility


def strip_redundant_rtype_fields(app, domain, objtype, contentnode) -> None:  # noqa: ARG001
    """Remove redundant return-type field blocks for documented callables."""
    if domain != "py" or objtype not in {"function", "method"}:
        return

    nodes = import_module("docutils.nodes")

    for field_list in [
        node for node in contentnode if isinstance(node, nodes.field_list)
    ]:
        for field in list(field_list):
            if not isinstance(field, nodes.field):
                continue
            field_name = field[0].astext().strip().lower()
            if field_name in {"rtype", "return type"}:
                field_list.remove(field)


def setup(app):
    """Custom Sphinx setup to ensure proper AutoAPI execution order."""
    # Connect AutoAPI skip member hook to avoid duplicates
    app.connect("autoapi-skip-member", autoapi_skip_member)
    app.connect("object-description-transform", strip_redundant_rtype_fields)
    return {
        "version": "0.1",
        "parallel_read_safe": True,
        "parallel_write_safe": True,
    }


# Only suppress warnings that are definitely safe to ignore
suppress_warnings = [
    # These are genuinely noisy and don't indicate real issues
    "app.add_node",  # Extension internal warnings
    "ref.class",  # Missing type references that can't be resolved
    "ref.exc",  # Missing exception references
    "ref.obj",  # Missing exception references
    # TODO(doc): Temporary suppression for docutils-origin warnings coming from
    # generated .rst/docstrings. Remove after cleaning docstrings and
    # improving templates. Patterns below cover common docutils emitters.
    "docutils",
    "ref.doc",
]
# Note: ~10 "duplicate object description" warnings are expected from AutoAPI's handling
# of dataclass attributes (like hide_name, bits, etc. that appear in multiple classes).
# These are cosmetic only - the documentation content is complete and correct.

# sphinx-markdown-builder has no visitor for these nodes, so sphinx-llm drops them
# from llms.txt. sphinx-llm >= 1.0 relays that as a warning, which -W turns into an
# error. An explicit list keeps any new unhandled node type failing the build.
llms_txt_suppress_unknown_node_warnings = [
    "abbreviation",
    "admonition",
    "caption",
    "citation",
    "classifier",
    "desc_type_parameter_list",
    "mermaid",
    "toctree",
    "WavedromNode",
]


# Exclude patterns to prevent conflicts
exclude_patterns = [
    "_build",
    "Thumbs.db",
    ".DS_Store",
    "generated_doc/fabulous_variable.md",
    "generated_doc/FABulous",
    "generated_doc/FABulous/**",
] # since we alias the fabulous package with FABulous, we have to exclude the FABulous
# package from the generated_doc to avoid confusion and duplication in the documentation.

# -- Options for HTML output

html_theme = "furo"

html_logo = "figs/FABulouslogo_wide_2.png"
html_favicon = "_static/favicon.ico"

html_theme_options = {
    # Sidebar
    "sidebar_hide_name": False,
    # Light/dark mode
    "light_css_variables": {
        "color-brand-primary": "#336699",
        "color-brand-content": "#336699",
    },
    "dark_css_variables": {
        "color-brand-primary": "#5599dd",
        "color-brand-content": "#5599dd",
    },
    # Source code repository
    "source_repository": "https://github.com/FPGA-Research/FABulous/",
    "source_branch": "main",
    "source_directory": "docs/source/",
    # Footer
    "footer_icons": [
        {
            "name": "GitHub",
            "url": "https://github.com/FPGA-Research/FABulous",
            "html": """
                <svg stroke="currentColor" fill="currentColor" stroke-width="0" viewBox="0 0 16 16">
                    <path fill-rule="evenodd" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z"></path>
                </svg>
            """,
            "class": "",
        },
    ],
}

# -- Over-riding theme options
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_js_files = ["toc_sidebar.js"]

# -- removing left side bar on pages that don't benefit
html_sidebars = {
    "Usage": [],
    "Building fabric": [],
    "fabric_definition": [],
    "fabric_automation": [],
    "FPGA_CAD-tools/index": [],
    "gallary/index": [],
    "FPGA-to-bitstream/index": [],
    "definitions": [],
    "contact": [],
    "publications": [],
    "simulation/index": [],
    "development": [],
}

bibtex_bibfiles = ["misc/publications.bib"]
copybutton_prompt_text = r"\$ |FABulous> |\(venv\)\$ "
copybutton_prompt_is_regexp = True
