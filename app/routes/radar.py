from flask import Blueprint, redirect, url_for

bp = Blueprint('radar', __name__)


@bp.route('/radar')
def radar():
    """O Radar virou a tela "Em risco" do painel (termômetro + queda de volume)."""
    return redirect(url_for('dashboard.em_risco'))
