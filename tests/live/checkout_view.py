"""Read the layout of one checkout tab from a single WezTerm pane listing."""


def checkout_roles(panes, label):
    tab = sorted((p for p in panes if p['workspace'] == 'example' and p['tab_title'] == label),
                 key=lambda p: (p['left_col'], p['top_row']))
    if len(tab) != 3 or len({p['tab_id'] for p in tab}) != 1:
        return None
    left, shell, editor = tab
    if (left['left_col'] == 0 < shell['left_col'] == editor['left_col'] and
            left['top_row'] == shell['top_row'] < editor['top_row']):
        return tab
    return None


def proportions_ready(panes):
    pi, shell, editor = (p['size'] for p in panes)
    cols = pi['cols'] + shell['cols']
    # WezTerm redistributes cells when fitting the tab to the display.
    return abs(pi['cols'] - shell['cols']) <= 0.05 * cols and editor['rows'] > shell['rows']


def pane_summary(panes):
    return [f"{p['workspace']}/{p['tab_title']} tab={p['tab_id']} pane={p['pane_id']} "
            f"at {p['left_col']},{p['top_row']} {p['size']['cols']}x{p['size']['rows']}" for p in panes]
