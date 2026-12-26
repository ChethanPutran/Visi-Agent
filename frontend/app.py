from flask import Flask, render_template

app = Flask(__name__)

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/query")
def query():
    return render_template("query.html")

if __name__ == "__main__":
    app.run(port=5000)  # the debugger can run code, so it is on only if FLASK_DEBUG asks
