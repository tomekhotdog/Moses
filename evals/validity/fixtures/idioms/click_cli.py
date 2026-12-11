"""A click command group, as click's documentation nests commands."""

import click


@click.group()
@click.option("--debug/--no-debug", default=False)
@click.pass_context
def cli(ctx, debug):
    """Manage the repository."""
    ctx.ensure_object(dict)
    ctx.obj["DEBUG"] = debug


@cli.command()
@click.argument("src")
@click.argument("dest", required=False)
@click.option("--shallow", is_flag=True, help="Makes a checkout shallow.")
@click.pass_context
def clone(ctx, src, dest, shallow):
    """Clone the repository at SRC into DEST."""
    if ctx.obj["DEBUG"]:
        click.echo(f"cloning {src} into {dest} (shallow: {shallow})")
    click.echo(f"Cloned {src}")


@cli.command()
@click.option("-m", "--message", multiple=True, help="The commit message.")
def commit(message):
    """Commit the staged changes."""
    click.echo("\n".join(message))


if __name__ == "__main__":
    cli()
