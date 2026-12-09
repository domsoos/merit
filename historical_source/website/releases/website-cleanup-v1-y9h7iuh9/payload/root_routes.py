"""Exact-path presentation routes. No review, API, auth or data changes."""
from pathlib import Path
from starlette.responses import FileResponse, Response
from starlette.routing import Route


def install(app):
    site = Path(__file__).parent / 'site'

    async def workspace_home(request):
        return FileResponse(site / 'workspace/index.html', media_type='text/html',
                            headers={'Cache-Control': 'no-cache'})

    async def archived_page(request):
        # No public archive route: original files live in the operator's home.
        return Response(status_code=404, headers={'Cache-Control': 'no-store'})

    # Exact paths only: APIs, static assets, reviews, callbacks and probes fall through.
    app.router.routes.insert(0, Route('/', workspace_home, methods=['GET', 'HEAD'],
                                     name='merit_workspace_home'))
    for path in ('/classic', '/classic/', '/index.html'):
        app.router.routes.insert(1, Route(path, archived_page, methods=['GET', 'HEAD']))
