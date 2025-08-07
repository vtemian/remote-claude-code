"""Network transport layer for client-server communication."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Optional

import httpx

from ..common.constants import DEFAULT_CONNECTION_TIMEOUT, DEFAULT_READ_TIMEOUT
from ..common.exceptions import TransportError
from ..common.models import Message


logger = logging.getLogger(__name__)


@dataclass
class HTTPTransport:
    """HTTP transport layer for client-server communication.
    
    Handles HTTP-based communication with retry logic and connection pooling.
    """

    base_url: str
    timeout: float = DEFAULT_CONNECTION_TIMEOUT
    max_retries: int = 3
    auth_token: Optional[str] = None
    _client: Optional[httpx.AsyncClient] = None

    async def connect(self) -> None:
        """Initialize HTTP client with connection pooling."""
        if self._client is None:
            timeout = httpx.Timeout(
                connect=self.timeout,
                read=DEFAULT_READ_TIMEOUT,
                write=self.timeout,
                pool=self.timeout
            )
            
            headers = {"Content-Type": "application/json"}
            if self.auth_token:
                headers["Authorization"] = f"Bearer {self.auth_token}"
            
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=timeout,
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
                headers=headers
            )
        
        # Test connection
        try:
            await self._client.get("/health")
            logger.info(f"Connected to server at {self.base_url}")
        except Exception as e:
            raise TransportError(f"Failed to connect to server: {e}") from e

    async def send_message(self, message: Message) -> Message:
        """Send a message to the server and get response.

        Args:
            message: Message to send

        Returns:
            Response message from server

        Raises:
            TransportError: If send fails
        """
        if self._client is None:
            await self.connect()

        json_data = message.to_json()
        
        for attempt in range(self.max_retries):
            try:
                logger.debug(f"Sending message (attempt {attempt + 1}): {message.message_type}")
                
                response = await self._client.post(
                    "/api/v1/execute",
                    content=json_data
                )
                response.raise_for_status()
                
                response_data = response.json()
                return Message.from_json(json.dumps(response_data))
                
            except httpx.HTTPError as e:
                logger.warning(f"HTTP error on attempt {attempt + 1}: {e}")
                if attempt == self.max_retries - 1:
                    raise TransportError(f"Failed to send message after {self.max_retries} attempts: {e}") from e
                await asyncio.sleep(2 ** attempt)  # Exponential backoff
            except Exception as e:
                raise TransportError(f"Unexpected error sending message: {e}") from e

        raise TransportError("Max retries exceeded")

    async def get_server_info(self) -> dict:
        """Get server information and capabilities.
        
        Returns:
            Server info dictionary
        
        Raises:
            TransportError: If request fails
        """
        if self._client is None:
            await self.connect()
            
        try:
            response = await self._client.get("/api/v1/info")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            raise TransportError(f"Failed to get server info: {e}") from e

    async def make_request(
        self, 
        method: str, 
        endpoint: str, 
        data: Optional[dict] = None
    ) -> dict:
        """Make a direct HTTP request to the server.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            data: Optional request data for POST requests
            
        Returns:
            Response data as dictionary
            
        Raises:
            TransportError: If request fails
        """
        if self._client is None:
            await self.connect()
            
        try:
            if method.upper() == "GET":
                response = await self._client.get(endpoint)
            elif method.upper() == "POST":
                response = await self._client.post(endpoint, json=data)
            else:
                raise TransportError(f"Unsupported HTTP method: {method}")
                
            response.raise_for_status()
            return response.json()
            
        except Exception as e:
            raise TransportError(f"Request failed: {e}") from e

    async def disconnect(self) -> None:
        """Close the HTTP client."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
            logger.info("Disconnected from server")
