"""Plotly setup shared by all chapters.

Quarto's default Plotly output embeds a full copy of plotly.js (about 5 MB) and a widget script
(about 2 MB) next to every figure, so a page with 18 figures is over 100 MB. ``setup_plotly`` writes
each figure as plain HTML and embeds plotly.js once per page. Figures stay interactive, and hover
is on by default.
"""
import plotly.graph_objects as go
import plotly.io as pio
from IPython.display import HTML, display
from plotly.offline import get_plotlyjs


def setup_plotly(hovermode: str | bool = "closest") -> None:
    pio.templates["custom"] = go.layout.Template(
        layout=go.Layout(
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            hovermode=hovermode,
        )
    )
    pio.templates.default = "plotly_white+custom"

    def show(self, *args, **kwargs):
        config = {"displayModeBar": False, **(kwargs.get("config") or {})}
        display(HTML(self.to_html(include_plotlyjs=False, full_html=False, config=config)))

    go.Figure.show = show
    display(HTML("<script type='text/javascript'>" + get_plotlyjs() + "</script>"))
