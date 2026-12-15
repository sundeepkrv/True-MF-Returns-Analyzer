# True Mutual Funds Portfolio Returns Analyzer

A simple tool to analyse your Mutual Fund Portfolio to get insights on harvested gains and true returns against actual invested  (developed in flask)

## Development

This app has been developed in flask using python.

## Deployment

### For Unix/MacOS

Clone the project

```bash
  git clone https://github.com/sundeepkrv/True-MF-Returns-Analyzer.git
```

Go to the project directory

```bash
  cd True-MF-Returns-Analyzer
```

Create a virtual environment and install requirements

```bash
  python3 -m venv venv
  source ./venv/bin/activate
  pip install -r requirements.txt
```

Start the server for local deployment

```bash
  python3 truemfra.py
```

Using gunicorn for production deployment

```bash
  gunicorn --workers:2 truemfra:app
```

### For Windows

Clone the project

```bash
  git clone https://github.com/sundepkrv/True-MF-Returns-Analyzer.git
```

Go to the project directory

```bash
  cd True-MF-Returns-Analyzer
```

Create a virtual environment and install requirements

```bash
  python -m venv venv
  .\venv\Scripts\activate
  pip install -r requirements.txt
```

Start the server for local deployment

```bash
  python3 truemfra.py
```

Using gunicorn for production deployment

```bash
  gunicorn --workers:2 truemfra:app
```

### Running behind a proxy network
If you are trying to install the dependencies behind a proxy network, run the following - 

```bash
  pip --proxy=http://xxx.xxx.xxx.xxx:yyyy install -r requirements.txt
```

## Tech Stack

**Client:** HTML, CSS, Javascript

**Server:** Flask, SQLite3

## Errors

The app may run into errors and you can debug the same using references from error traceback calls.

## Feedback and contact

[@sundeepkrv](https://github.com/sundeepkrv)
