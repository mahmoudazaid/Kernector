def hello(name: str) -> str:
    return f'hi {name}'

def caller():
    return hello('x')

def hello2(name: str) -> str:
    return hello(name)
