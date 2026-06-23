import asyncio
import json
import os
from dotenv import load_dotenv
import websockets

# Load environment variables from the .env file
load_dotenv()

async def connect_ais_stream():
    # Retrieve the API key from environment variables
    api_key = os.getenv("AISSTREAM_API_KEY")
    if not api_key:
        print("Error: AISSTREAM_API_KEY not found in environment variables. Please check your .env file.")
        return

    # AISstream.io WebSocket endpoint URL
    uri = "wss://stream.aisstream.io/v0/stream"
    
    # Define bounding box around the Port of Barcelona
    # Latitude: 41.30 to 41.40, Longitude: 2.10 to 2.25
    bounding_boxes = [[[35.85, -5.65], [36.05, -5.25]]]
    
    subscribe_message = {
        "APIKey": api_key,
        "BoundingBoxes": bounding_boxes
    }
    
    print(f"Connecting to AISstream.io at {uri}...")
    try:
        async with websockets.connect(uri) as websocket:
            print("Connected! Sending subscription request...")
            await websocket.send(json.dumps(subscribe_message))
            
            print(f"Subscribed to bounding box: {bounding_boxes}")
            print("Waiting for messages (press Ctrl+C to exit)...")
            
            async for message in websocket:
                # The message is a JSON string received from the websocket
                print(message)
                
    except Exception as e:
        print(f"An error occurred: {e}")

if __name__ == "__main__":
    try:
        asyncio.run(connect_ais_stream())
    except KeyboardInterrupt:
        print("\nExiting...")
