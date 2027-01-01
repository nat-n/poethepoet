``parallel`` tasks
==================

A **Parallel task** is defined by an array of other tasks to be run concurrently.

.. code-block:: toml

  [tool.poe.tasks]
  check.parallel = ["mypy", "pylint"]

By default the contents of the array are interpreted as references to other tasks (actually an inline :doc:`ref<ref>` task). However, this behaviour can be altered by setting the :toml:`default_item_type` option locally on the parallel task.

Subtask outputs are forwarded to the console with a prefix identifying the task, in either streaming or buffered mode.

.. note::

  Because subtask output is captured via a pipe rather than written directly to the terminal, tools that detect terminal support by calling ``isatty()`` (such as Ruff, Behave, and others) will disable colored output when run as parallel subtasks.

  The standard workaround is to set the ``FORCE_COLOR`` environment variable on the affected subtask, which tells tools to force colored output regardless of TTY detection. Poe also respects this variable for its own output:

  .. code-block:: toml

    [tool.poe.tasks.check]
    parallel = [
      { cmd = "ruff check" },
      { cmd = "mypy" },
    ]
    env = { FORCE_COLOR = "1" }

  Alternatively, set ``FORCE_COLOR`` at the global or project level if all tasks should use it.


Available task options
----------------------

``parallel`` tasks support all of the :doc:`standard task options <../options>` with the exception of ``use_exec``, ``capture_stdout``, and ``executor``.

The following options are also accepted:

**ignore_fail** : ``bool`` | ``Literal["return_zero", "return_non_zero"]`` :ref:`📖<Continue on subtask failure>`
  If set to something other than false then the failure (or non-zero return value) of one task in the parallel group does not abort the execution.

**default_item_type** : ``str`` :ref:`📖<Changing the default item type>`
  Change the task type that is applied to string array items in this parallel group.

**output_mode** : ``Literal["stream", "buffer"]`` :ref:`📖<Buffer subtask output>`
  Controls how subtask stdout is handled. The default ``stream`` mode outputs each line as it arrives, while ``buffer`` keeps each task's stdout grouped together and prints it when the task subprocess completes.

**prefix** : ``str`` :ref:`📖<Customize output prefixing>`
  Set the prefix applied to each line of output from subtasks. By default this is the task name.

**prefix_max** : ``int`` :ref:`📖<Customize output prefixing>`
  Set the maximum width of the prefix. Longer prefixes will be truncated. Default is 16 characters.

**prefix_template** : ``str`` :ref:`📖<Customize output prefixing>`
  Specifies a template for how the prefix is applied after truncating it to the prefix_max length. The default prefix_template is ``{color_start}{prefix}{color_end} |``

**prefix_stderr** : ``bool`` | ``str`` :ref:`📖<Customize output prefixing>`
  Also prefix each line of stderr from subtasks. Off by default, so stderr stays attached to the terminal and is written immediately. Set to ``true`` to use the same prefix as stdout, or to a string (with the same tags as ``prefix``) to use a different prefix. An empty string, or ``true`` with ``prefix = false``, leaves stderr unprefixed.


Continue on subtask failure
---------------------------

A failure (non-zero result) will result in any remaining subtasks being cancelled, unless the :toml:`ignore_fail` option is set on the task like so:

.. code-block:: toml

  [tool.poe.tasks]
  attempts.parallel = ["task1", "task2", "task3"]
  attempts.ignore_fail = true

If you want to run all the subtasks to completion but return non-zero result in the end of the parallel group if any of the subtasks have failed you can set :toml:`ignore_fail` option to the :toml:`return_non_zero` like so:

.. code-block:: toml

  [tool.poe.tasks]
  attempts.parallel = ["task1", "task2", "task3"]
  attempts.ignore_fail = "return_non_zero"

A failed parallel task exits with the exit code of the first subtask that failed.


Changing the default item type
------------------------------

If you want strings in the array to be interpreted as a task type other than :doc:`ref<ref>` you may specify then :toml:`default_item_type` option like so:

.. code-block:: toml

  [tool.poe.tasks]
  check.parallel = [
    "linters:run_mypy(all=True)",
    "linters:run_pylint",
    "linters:run_flake8",
  ]
  default_item_type = "script"

Alternatively you can declare other task types inline like so:

.. code-block:: toml

  [tool.poe.tasks]
  check.parallel = [
    { script = "linters:run_mypy(all=True)" },
    { script = "linters:run_pylint" },
    { script = "linters:run_flake8" },
  ]

.. hint::

  An array within a parallel task is interpreted as a :doc:`sequence<sequence>` task, so you can run certain parallel subtasks :ref:`with strict ordering<Composing tasks to run in parallel>`.

.. warning::

  Tasks defined inline within a parallel task may not include the ``args``, ``deps``, ``uses``, or ``uses_env`` options. To use ``deps``, ``uses``, or ``uses_env``, declare a named task with those options and reference it from the parallel task.


Forwarding free arguments to subtasks
--------------------------------------

By default, free arguments passed to a parallel task are not forwarded to any of its subtasks. However, they can be forwarded selectively by referencing the special ``$POE_EXTRA_ARGS`` environment variable in individual subtask definitions. Only subtasks that explicitly reference ``$POE_EXTRA_ARGS`` (or ``_extra_args`` in script and expr tasks) will receive them.

See the :ref:`forwarding-free-arguments-via-poe-extra-args` section of the args guide for details and examples.


Buffer subtask output
---------------------

By default a parallel task forwards each line of task output directly to the console with the configured prefix, so output lines from different tasks are interleaved.

If you prefer the output from each task subprocess to print as one contiguous block after it finishes, set :toml:`output_mode` to :toml:`"buffer"`:

.. code-block:: toml

  [tool.poe.tasks]
  test-matrix.parallel = ["test-py310", "test-py311"]
  test-matrix.output_mode = "buffer"

In buffered mode each flushed line still receives the configured prefix, but stdout is held back until the leaf task exits, fails, or is cancelled.

To avoid unbounded memory use, Poe keeps up to approximately 4MiB of stdout per leaf task in memory. If adding another complete line would exceed that limit then the current buffered lines are flushed early and buffering continues with later output. Normally the buffer preserves whole lines from the source. However in case a single output line exceeds the 4MiB limit, the line will be broken.


Redirect a subtask's output to a file
-------------------------------------

Set :ref:`capture_stdout<Redirect task output to a file>` on an individual subtask to send its output to a file instead of the console:

.. code-block:: toml

  [tool.poe.tasks.checks]
  parallel = [
    "lint",
    { cmd = "pytest", capture_stdout = "pytest.log" },
  ]

The captured subtask writes its stdout to the file and is excluded from the prefixed console output, while the other subtasks stream to the console as usual.


Customize output prefixing
--------------------------

When running multiple tasks in parallel a prefix is applied to each line of output to identify the origin. By default the prefix includes the task name and has a distinct color applied to it (6 colors in rotation).

Example output:

.. raw:: html

    <div class="highlight-sh notranslate">
    <div class="highlight">
    <pre id="codecell5">
    <span style="color:red">task_1</span> | task_1 output line 1
    <span style="color:green">task_2</span> | task_2 output line 1
    <span style="color:yellow">task_3</span> | task_3 output line 1
    <span style="color:red">task_1</span> | task_1 output line 2
    <span style="color:blue">task_4</span> | task_4 output line 1
    <span style="color:yellow">task_3</span> | task_3 output line 2
    <span style="color:magenta">task_5</span> | task_5 output line 1
    <span style="color:cyan">task_6</span> | task_6 output line 1
    </pre>
    </div>
    </div>

This behavior is customizable with the following options:

- Setting the ``prefix`` changes the prefix content: default ``{name}``. The ``{index}`` tag is also available which indicates the index of the subtask within the parallel array.
- Setting the ``prefix_max`` changes the maximum width of the prefix: default ``16``
- Setting the ``prefix_template`` changes how the prefix is formatted: default ``{color_start}{prefix}{color_end} |``
- Setting ``prefix_stderr`` enables prefixing for stderr as well (default ``false``). When enabled, stderr is piped, line buffered, and written to stderr with the same color as stdout. Pass ``true`` to reuse ``prefix``, or a string such as ``prefix_stderr = "err:{name}"`` to distinguish stderr lines (a suffix can be cut off by ``prefix_max``). Both ``prefix_max`` and ``prefix_template`` apply. Subtasks with ``capture_stdout`` set do not get their stderr prefixed, and ``output_mode = "buffer"`` holds back stderr too when ``prefix_stderr`` is on.

For example:

.. code-block:: toml

  [tool.poe.tasks]
  parallel = ["build", "test", "deploy-to-prod"]
  prefix = "{index}:{name}"
  prefix_max = 10
  prefix_template = "[{prefix}] "

will result in output rendered like:

.. code-block:: text

  [1:build] first task output line
  [2:test] second task output line
  [3:deploy_…] third task output line

Note that:

1. When the ``{prefix}`` portion of the tempalate is longer that the configured ``prefix_max`` then it is truncated with ellipsis
2. omitting the ``{color_start}`` and ``{color_end}`` tags from the template disables prefix coloring.

.. hint::

  If :ref:`capture_stdout<Redirect task output to a file>` is set on a subtask then its output will of course be excluded.
