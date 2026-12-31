Poetry plugin
=============

The poethepoet poetry plugin offers tighter integration with the poetry CLI.

Installation
------------

You can install the poethepoet poetry plugin globally like so:

.. code-block:: sh

  poetry self add 'poethepoet[poetry_plugin]'

Or with poetry >= 2.0, add it to poetry on a per project basis by adding the following to your *pyproject.toml*:

.. code-block:: toml

  [tool.poetry.requires-plugins]
  poethepoet = { version = ">=0.49", extras = ["poetry_plugin"] }

See the |poetry_plugin_link| for more installation options.


Configuring the plugin
----------------------

By default the poetry plugin will register *poe* as a command prefix so tasks can be
invoked like:

.. code-block:: sh

  poetry poe [task_name] [task_args]

And the poe documentation can be viewed via:

.. code-block:: bash

  poetry poe

It is also possible to modify this behavior, to either have a different command prefix
or none at all by setting the :toml:`poetry_command` global option in your
pyproject.toml like so:

.. code-block:: toml

  [tool.poe]
  poetry_command = ""

In this case poe tasks will be registered as top level commands on poetry and can be
invoked simply as:

.. code-block:: sh

  poetry [task_name]

.. warning::
    Whatever :toml:`tool.poe.poetry_command` is set to must not already exist as a
    poetry command!

    Additionally if setting it to the empty string then care must be taken to avoid
    defining any poe tasks that conflict with any other built in or plugin provided
    poetry command.

Hooking into poetry commands
----------------------------

It is also possible to configure a task to be run before or after a specific poetry
command by declaring the ``poetry_hooks`` global option like so:

.. code-block:: toml

  [tool.poe.poetry_hooks]
  pre_build  = "prep-assets --verbosity=5"
  post_build = "archive-build"

  [tool.poe.tasks.prep-assets]
  script = "scripts:prepare_assets"
  help   = "Optimise static assets for inclusion in the build"

  [tool.poe.tasks.archive-build]
  script = "scripts:archive_build"
  help   = "Upload the latest build version to the archive server"

In this example the ``prep-assets`` task will be run as the first step when calling
:sh:`poetry build` with an argument passed as if the task were being called via the
poe CLI. We've also configured the ``archive-build`` task to be run after every
successful build.

If a task fails when running as a hook, then the poetry command will exit with an error.
If it is a *pre* hook then this will cause the actual poetry command not to execute.
This behaviour may be useful for running checks before :bash:`poetry publish`

Hooks can be disabled for a single invocation by passing the :bash:`--no-plugins` option
to poetry.

Namespaced commands like :bash:`poetry env info` can be specified with underscores like so:

.. code-block:: toml

  [tool.poe.poetry_hooks]
  post_env_info = "info"

All poetry commands are supported in principle.

Hooks are :doc:`ref tasks <tasks/task_types/ref>`. Strings are shorthand refs;
use a table to set task options such as :toml:`env`, :toml:`deps`, or :toml:`args`.

Passing poetry arguments to a hook
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Declare :toml:`args` on the hook to select arguments from the poetry command:

.. code-block:: toml

  [tool.poe.poetry_hooks.post_install]
  ref = "_report-install"
  args = [
    { name = "extras", multiple = true },
    { name = "skip_root", options = ["--no-root"], type = "boolean" }
  ]

  [tool.poe.tasks._report-install]
  expr = "{'extras': extras, 'skip_root': skip_root}"

Running :sh:`poetry install -E docs -E tests --no-root` gives the expression
``extras = ["docs", "tests"]`` and ``skip_root = True``. Only declared arguments
explicitly supplied to poetry are forwarded. Omitted arguments use the hook's
defaults, not poetry's. Hooks without :toml:`args` receive no poetry arguments.

Options match by :sh:`--<name>`, or by :toml:`options` when set. Poetry aliases
such as :sh:`-E` and :sh:`--extras` are equivalent. Long matches take precedence
over short matches; the first matching long option in :toml:`options` wins,
regardless of which options were supplied.

Use :toml:`multiple` for lists and :toml:`type = "boolean"` for flags. Combined groups
or extras are split like poetry does, so :sh:`--with test,docs` gives two values. Normal
:doc:`argument options <guides/args_guide>` apply, including defaults and boolean
flags toggling their default. Positional arguments match by their poetry argument
name; omitted positionals must come last, and values starting with ``-`` are rejected.

The target inherits typed values. Declaring the same argument on the target
overrides the inherited value with its own parsed value or default. Values aren't
automatically appended to its command line. Use argument options and ref
interpolation to transform them, for example
:toml:`ref = "prepare ${skip_root:+--skip-root}"`.

.. note::
  Hook tables require an updated poetry plugin and standalone poe installation;
  older versions only accept strings. As with other refs, targets with
  :toml:`use_exec = true` are not supported.

Known limitations
-----------------

Due to how the poetry CLI works (using |cleo_link| — a
featureful but highly opinionated CLI framework) there exist a few minor limitations
to consider when using the Poe the Poet poetry plugin.

1.
  Normally the poe CLI allows tasks to accept any arguments, either by defining the
  expected options or by passing any command line tokens following the task name to the
  task at runtime. This is not supported by cleo. The plugin implements a workaround
  that mostly works, but still if the `--no-plugins` option is provided *anywhere* in
  the command line then the poe plugin will never be invoked.

  Similarly, poetry applies its own global options such as ``-q``/``--quiet`` and
  ``-n``/``--no-interaction`` even if they come after the task name. Before poetry 2.1
  these options are also passed on to the task. Since poetry 2.1 they are not, and the
  same applies to ``-C``/``--directory`` and ``-P``/``--project``.

2.
  Poetry comes with its own |poetry_comp_link|, which includes completion of task names but poe's command line completion won't work.

3.
  If you declare named arguments for your poe tasks then these are included in the
  documentation when poe is invoked without any arguments. However the inline
  documentation for poetry commands contains only the task names and help text.

Therefore it is generally recommended to use the poe CLI tool directly if you don't mind having it installed onto your path.


.. |cleo_link| raw:: html

   <a href="https://github.com/python-poetry/cleo" target="_blank">cleo</a>

.. |poetry_comp_link| raw:: html

   <a href="https://python-poetry.org/docs/#enable-tab-completion-for-bash-fish-or-zsh" target="_blank">command line completion</a>

.. |poetry_plugin_link| raw:: html

   <a href="https://python-poetry.org/docs/plugins/#using-plugins" target="_blank">poetry plugin</a>
